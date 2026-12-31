// SPDX-License-Identifier: MPL-2.0
//! Design wizards: clocking (PLL), IP cores, pin and timing constraints, and memory
//! initialisation files.
//!
//! The wizards never touch the disk or the editor. [`WizardsHub::ui`] returns the files the
//! user asked to add; the application shell decides how to merge them into the project (and
//! asks before replacing an existing file).

use crate::theme::{self, icon, pal, Status};
use eframe::egui;
use egui::{Align, Color32, Layout, Margin, Pos2, Rect, RichText, Rounding, Sense, Ui, UiBuilder, Vec2};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

// =============================================================================================
// Public API
// =============================================================================================

/// A top-level port extracted from the active project's HDL sources.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct WizardPort {
    pub name: String,
    /// Declared vector bounds `(msb, lsb)` (e.g. `Some((15, 8))` for `[15:8]`,
    /// `Some((0, 7))` for `(0 to 7)`), or `None` for scalar or unresolved-width ports.
    pub range: Option<(i64, i64)>,
    /// True when a vector range was declared (e.g. `[WIDTH-1:0]`) but could not be evaluated
    /// statically; prevents collapsing parameterized buses into 1-bit scalars.
    pub unresolved_range: bool,
    pub is_input: bool,
}

/// Maximum vector width expanded automatically into per-bit pin entries (`[1023:0]` = 1024 bits).
pub const MAX_EXPAND_BITS: u64 = crate::chip_planner::MAX_EXPAND_BITS;

impl WizardPort {
    pub fn scalar(name: impl Into<String>, is_input: bool) -> Self {
        Self { name: name.into(), range: None, unresolved_range: false, is_input }
    }

    pub fn vector(name: impl Into<String>, msb: i64, lsb: i64, is_input: bool) -> Self {
        Self { name: name.into(), range: Some((msb, lsb)), unresolved_range: false, is_input }
    }

    /// True width in bits when statically known, or `None` for unresolved parameterized widths.
    /// Does not collapse oversized spans (> 1024) to 1.
    pub fn width(&self) -> Option<u64> {
        if self.unresolved_range {
            return None;
        }
        match self.range {
            Some((a, b)) => Some(a.abs_diff(b).saturating_add(1)),
            None => Some(1),
        }
    }

    /// Reason this vector port is skipped from automatic per-bit pin expansion, or `None` if it
    /// expands cleanly.
    pub fn skip_reason(&self) -> Option<String> {
        if self.unresolved_range {
            return Some(format!("{} (parameterized width)", self.name));
        }
        if let Some(w) = self.width() {
            if w > MAX_EXPAND_BITS {
                return Some(format!("{} ({w} bits > {MAX_EXPAND_BITS})", self.name));
            }
        }
        None
    }

    /// Expands this port into per-bit constraint names, preserving declared bit indices
    /// (e.g. `[15:8]` -> `port[15]`, `port[14]`, ..., `port[8]`). Unresolved or oversized
    /// (`> MAX_EXPAND_BITS`) vectors return an empty list instead of emitting a bogus bare
    /// scalar pin name; check [`WizardPort::skip_reason`] to surface a diagnostic note.
    pub fn bit_names(&self) -> Vec<String> {
        if self.skip_reason().is_some() {
            return Vec::new();
        }
        match self.range {
            Some((msb, lsb)) => {
                if msb >= lsb {
                    (lsb..=msb).rev().map(|b| format!("{}[{b}]", self.name)).collect()
                } else {
                    (msb..=lsb).map(|b| format!("{}[{b}]", self.name)).collect()
                }
            }
            None => vec![self.name.clone()],
        }
    }
}

/// What the wizards need to know about the open project. Set every frame before `ui`.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct WizardContext {
    /// Toolchain flow of the selected device: `ice40`, `ecp5`, `machxo2` or `nexus`.
    pub flow: String,
    pub device: String,
    pub package: String,
    pub project_dir: Option<PathBuf>,
    /// Existing constraints file in the project (bare file name, e.g. `pins.pcf`).
    pub constraints_file: Option<String>,
    /// Top-level ports with declared bit ranges. May be empty.
    pub top_ports: Vec<WizardPort>,
    /// Monotonic filesystem revision bumped when project files are saved, created or refreshed.
    pub fs_rev: u64,
}

/// A file the user asked to add to the project.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct GeneratedFile {
    /// Sanitised bare file name (no directories, no `..`).
    pub name: String,
    pub content: String,
    /// `true`: append to the existing file (create it if missing). `false`: new file.
    pub append: bool,
}

impl GeneratedFile {
    /// Whether a file with this name already exists in `dir`.
    pub fn exists_in(&self, dir: &Path) -> bool {
        dir.join(&self.name).is_file()
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum WizardTab {
    #[default]
    Library,
    Diagram,
    Clocking,
    IpCores,
    Constraints,
    Memory,
}

/// Lattice device family.
#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum Family {
    #[default]
    Ice40,
    Ecp5,
    MachXo2,
    Nexus,
}

impl Family {
    pub fn from_flow(flow: &str) -> Self {
        match flow.trim().to_ascii_lowercase().as_str() {
            "ecp5" => Family::Ecp5,
            "machxo2" | "machxo3" | "machxo" => Family::MachXo2,
            "nexus" => Family::Nexus,
            _ => Family::Ice40,
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Family::Ice40 => "iCE40",
            Family::Ecp5 => "ECP5",
            Family::MachXo2 => "MachXO2/3",
            Family::Nexus => "Nexus",
        }
    }

    pub fn native_format(self) -> ConsFormat {
        match self {
            Family::Ice40 => ConsFormat::Pcf,
            Family::Ecp5 | Family::MachXo2 => ConsFormat::Lpf,
            Family::Nexus => ConsFormat::Pdc,
        }
    }

    /// Data bits in one embedded block RAM.
    fn ebr_bits(self) -> usize {
        match self {
            Family::Ice40 => 4096,
            Family::Ecp5 | Family::Nexus => 16384,
            Family::MachXo2 => 8192,
        }
    }

    fn ebr_name(self) -> &'static str {
        match self {
            Family::Ice40 => "4 Kbit EBR",
            Family::Ecp5 | Family::Nexus => "18 Kbit EBR",
            Family::MachXo2 => "9 Kbit EBR",
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum Hdl {
    #[default]
    Verilog,
    Vhdl,
}

impl Hdl {
    pub fn ext(self) -> &'static str {
        match self {
            Hdl::Verilog => "v",
            Hdl::Vhdl => "vhd",
        }
    }
}

// =============================================================================================
// Names
// =============================================================================================

const RESERVED: &[&str] = &[
    // Verilog / SystemVerilog
    "always", "and", "assign", "begin", "buf", "case", "casex", "casez", "default", "defparam",
    "disable", "edge", "else", "end", "endcase", "endfunction", "endmodule", "endtask", "event",
    "for", "force", "forever", "fork", "function", "if", "initial", "inout", "input", "integer",
    "join", "localparam", "logic", "module", "nand", "negedge", "nor", "not", "or", "output",
    "parameter", "posedge", "real", "reg", "repeat", "signed", "task", "time", "tri", "wait",
    "while", "wire", "xor", "xnor", "generate", "genvar", "bit", "byte", "int", "interface",
    // VHDL
    "abs", "access", "after", "alias", "all", "architecture", "array", "assert", "attribute",
    "block", "body", "buffer", "bus", "component", "configuration", "constant", "downto",
    "elsif", "entity", "exit", "file", "group", "guarded", "impure", "in", "inertial", "is",
    "label", "library", "linkage", "literal", "loop", "map", "mod", "new", "next", "null", "of",
    "on", "open", "others", "out", "package", "port", "postponed", "procedure", "process", "pure",
    "range", "record", "register", "reject", "rem", "report", "return", "rol", "ror", "select",
    "severity", "shared", "signal", "sla", "sll", "sra", "srl", "subtype", "then", "to",
    "transport", "type", "unaffected", "units", "until", "use", "variable", "when", "with",
];

/// Checks that `name` is a legal module/entity name in both Verilog and VHDL.
pub fn validate_ident(name: &str) -> Result<(), String> {
    if name.is_empty() {
        return Err("Enter a name.".into());
    }
    if name.len() > 64 {
        return Err("Use at most 64 characters.".into());
    }
    let first = name.chars().next().unwrap_or('_');
    if !first.is_ascii_alphabetic() {
        return Err("Start the name with a letter.".into());
    }
    if !name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
        return Err("Use only letters, digits and underscores.".into());
    }
    if name.contains("__") || name.ends_with('_') {
        return Err("VHDL doesn't allow double or trailing underscores.".into());
    }
    if RESERVED.contains(&name.to_ascii_lowercase().as_str()) {
        return Err(format!("\"{name}\" is a reserved word."));
    }
    Ok(())
}

/// Reduces `raw` to a safe bare file name inside the project folder.
///
/// Only the last path component is kept, characters outside `[A-Za-z0-9_.-]` become `_`,
/// leading dots are dropped (so `..` can never survive) and the extension is forced into
/// `allowed_exts` (appending `allowed_exts[0]` otherwise). Returns `None` if nothing usable
/// remains.
pub fn sanitize_file_name(raw: &str, allowed_exts: &[&str]) -> Option<String> {
    let last = raw.trim().rsplit(['/', '\\']).next().unwrap_or("");
    let mut s: String = last
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() || c == '_' || c == '-' || c == '.' { c } else { '_' })
        .collect();
    while s.contains("..") {
        s = s.replace("..", ".");
    }
    let s = s.trim_start_matches(['.', '-']).trim_end_matches('.').to_string();
    if s.is_empty() {
        return None;
    }
    let (stem, ext) = match s.rsplit_once('.') {
        Some((st, e)) if !st.is_empty() => (st.to_string(), e.to_ascii_lowercase()),
        _ => (s.clone(), String::new()),
    };
    let stem = if stem.is_empty() { "file".to_string() } else { stem };
    let reserved = ["con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "lpt1", "lpt2", "lpt3"];
    let stem = if reserved.contains(&stem.to_ascii_lowercase().as_str()) {
        format!("{stem}_file")
    } else {
        stem
    };
    let ext_ok = allowed_exts.is_empty() || allowed_exts.iter().any(|e| e.eq_ignore_ascii_case(&ext));
    let name = if ext_ok && !ext.is_empty() {
        format!("{stem}.{ext}")
    } else if let Some(def) = allowed_exts.first() {
        if ext.is_empty() {
            format!("{stem}.{def}")
        } else {
            format!("{stem}_{ext}.{def}")
        }
    } else {
        stem
    };
    if name.len() > 96 {
        return None;
    }
    Some(name)
}

/// Formats a number with up to `dec` decimals, trimming trailing zeros.
fn num(v: f64, dec: usize) -> String {
    let s = format!("{v:.dec$}");
    if s.contains('.') {
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    } else {
        s
    }
}

fn fill(tpl: &str, vars: &[(&str, String)]) -> String {
    let mut s = tpl.to_string();
    for (k, v) in vars {
        s = s.replace(&format!("@{k}@"), v);
    }
    s
}

// =============================================================================================
// PLL solver
// =============================================================================================

/// Legal frequency windows of a PLL, in MHz.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct PllLimits {
    pub fin: (f64, f64),
    pub pfd: (f64, f64),
    pub vco: (f64, f64),
    pub fout: (f64, f64),
}

/// Datasheet operating windows. `None` for families the wizard can't generate.
pub fn pll_limits(f: Family) -> Option<PllLimits> {
    match f {
        // iCE40 LP/HX/UltraPlus sysCLOCK PLL (SB_PLL40_*), simple feedback.
        Family::Ice40 => Some(PllLimits {
            fin: (10.0, 133.0),
            pfd: (10.0, 133.0),
            vco: (533.0, 1066.0),
            fout: (16.0, 275.0),
        }),
        // ECP5 EHXPLLL.
        Family::Ecp5 => Some(PllLimits {
            fin: (8.0, 400.0),
            pfd: (3.125, 400.0),
            vco: (400.0, 800.0),
            fout: (3.125, 400.0),
        }),
        // MachXO2/MachXO3 EHXPLLJ, integer mode.
        Family::MachXo2 => Some(PllLimits {
            fin: (7.0, 400.0),
            pfd: (7.0, 400.0),
            vco: (400.0, 800.0),
            fout: (1.5625, 400.0),
        }),
        Family::Nexus => None,
    }
}

const NEXUS_PLL_MSG: &str = "Nexus PLLs need loop-filter settings that only Lattice Radiant's PLL module computes, so the wizard doesn't generate them. Create the PLL in Radiant (IP Catalog > Module > PLL) and add the file to the project.";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PllParams {
    /// SB_PLL40_CORE / SB_PLL40_PAD, FEEDBACK_PATH = SIMPLE.
    Ice40 { divr: u32, divf: u32, divq: u32, filter_range: u32 },
    /// EHXPLLL (ECP5) / EHXPLLJ (MachXO2/3) with CLKOP feedback.
    Ehx { clki_div: u32, clkfb_div: u32, clkop_div: u32 },
}

#[derive(Clone, Debug, PartialEq)]
pub struct PllSolution {
    pub family: Family,
    pub fin_mhz: f64,
    pub target_mhz: f64,
    pub params: Option<PllParams>,
    pub achieved_mhz: f64,
    pub pfd_mhz: f64,
    pub vco_mhz: f64,
    /// Problems that prevent generation.
    pub errors: Vec<String>,
    /// Things worth knowing that don't prevent generation.
    pub warnings: Vec<String>,
}

impl PllSolution {
    pub fn is_valid(&self) -> bool {
        self.params.is_some() && self.errors.is_empty()
    }

    pub fn error_ppm(&self) -> f64 {
        if self.target_mhz > 0.0 {
            (self.achieved_mhz - self.target_mhz) / self.target_mhz * 1e6
        } else {
            0.0
        }
    }
}

fn ice40_filter_range(pfd: f64) -> u32 {
    if pfd < 17.0 {
        1
    } else if pfd < 26.0 {
        2
    } else if pfd < 44.0 {
        3
    } else if pfd < 66.0 {
        4
    } else if pfd < 101.0 {
        5
    } else {
        6
    }
}

/// Finds the divider settings that get closest to `fout` while keeping every internal
/// frequency inside the datasheet windows.
pub fn solve_pll(family: Family, fin: f64, fout: f64) -> PllSolution {
    let mut s = PllSolution {
        family,
        fin_mhz: fin,
        target_mhz: fout,
        params: None,
        achieved_mhz: 0.0,
        pfd_mhz: 0.0,
        vco_mhz: 0.0,
        errors: Vec::new(),
        warnings: Vec::new(),
    };
    let Some(lim) = pll_limits(family) else {
        s.errors.push(NEXUS_PLL_MSG.into());
        return s;
    };
    if !fin.is_finite() || !fout.is_finite() || fin <= 0.0 || fout <= 0.0 {
        s.errors.push("Enter input and output frequencies.".into());
        return s;
    }
    if fin < lim.fin.0 || fin > lim.fin.1 {
        s.errors.push(format!(
            "Input {} MHz is outside the {}–{} MHz the {} PLL accepts.",
            num(fin, 4),
            num(lim.fin.0, 4),
            num(lim.fin.1, 4),
            family.label()
        ));
    }
    if fout < lim.fout.0 || fout > lim.fout.1 {
        s.errors.push(format!(
            "Output {} MHz is outside the {}–{} MHz the {} PLL can produce.",
            num(fout, 4),
            num(lim.fout.0, 4),
            num(lim.fout.1, 4),
            family.label()
        ));
    }
    if !s.errors.is_empty() {
        return s;
    }

    const EPS: f64 = 1e-9;
    let in_range = |v: f64, r: (f64, f64)| v >= r.0 - EPS && v <= r.1 + EPS;

    match family {
        Family::Ice40 => {
            // F_vco = F_in * (DIVF+1) / (DIVR+1); F_out = F_vco / 2^DIVQ (same search as icepll).
            let mut best: Option<(f64, u32, u32, u32, f64, f64, f64)> = None;
            for divr in 0u32..=15 {
                let pfd = fin / (divr + 1) as f64;
                if !in_range(pfd, lim.pfd) {
                    continue;
                }
                for divf in 0u32..=127 {
                    let vco = pfd * (divf + 1) as f64;
                    if !in_range(vco, lim.vco) {
                        continue;
                    }
                    for divq in 1u32..=6 {
                        let out = vco / (1u32 << divq) as f64;
                        if !in_range(out, lim.fout) {
                            continue;
                        }
                        let err = (out - fout).abs();
                        if best.map_or(true, |b| err < b.0 - EPS) {
                            best = Some((err, divr, divf, divq, out, vco, pfd));
                        }
                    }
                }
            }
            if let Some((_, divr, divf, divq, out, vco, pfd)) = best {
                s.params = Some(PllParams::Ice40 { divr, divf, divq, filter_range: ice40_filter_range(pfd) });
                s.achieved_mhz = out;
                s.vco_mhz = vco;
                s.pfd_mhz = pfd;
            }
        }
        Family::Ecp5 | Family::MachXo2 => {
            // Feedback from CLKOP: F_out = F_in / CLKI_DIV * CLKFB_DIV; F_vco = F_out * CLKOP_DIV.
            // Ties are broken towards a VCO in the middle of its range (as ecppll does).
            let (clki_max, fb_max, op_max) = if family == Family::Ecp5 { (128u32, 80u32, 128u32) } else { (128, 128, 128) };
            let mid = (lim.vco.0 + lim.vco.1) / 2.0;
            let mut best: Option<(f64, f64, u32, u32, u32, f64, f64, f64)> = None;
            for clki in 1..=clki_max {
                let pfd = fin / clki as f64;
                if !in_range(pfd, lim.pfd) {
                    continue;
                }
                for fb in 1..=fb_max {
                    let out = pfd * fb as f64;
                    if !in_range(out, lim.fout) {
                        continue;
                    }
                    let op_lo = ((lim.vco.0 - EPS) / out).ceil().max(1.0) as u32;
                    let op_hi = (((lim.vco.1 + EPS) / out).floor() as u32).min(op_max);
                    if op_lo > op_hi {
                        continue;
                    }
                    // Closest VCO to mid-range; on an exact tie the smaller divider wins.
                    let f = ((mid / out).floor() as u32).clamp(op_lo, op_hi);
                    let c = (f + 1).clamp(op_lo, op_hi);
                    let op = if (out * c as f64 - mid).abs() < (out * f as f64 - mid).abs() - EPS { c } else { f };
                    let vco = out * op as f64;
                    let err = (out - fout).abs();
                    let dist = (vco - mid).abs();
                    let better = match best {
                        None => true,
                        Some(b) => err < b.0 - EPS || ((err - b.0).abs() <= EPS && dist < b.1 - EPS),
                    };
                    if better {
                        best = Some((err, dist, clki, fb, op, out, vco, pfd));
                    }
                }
            }
            if let Some((_, _, clki, fb, op, out, vco, pfd)) = best {
                s.params = Some(PllParams::Ehx { clki_div: clki, clkfb_div: fb, clkop_div: op });
                s.achieved_mhz = out;
                s.vco_mhz = vco;
                s.pfd_mhz = pfd;
            }
        }
        Family::Nexus => {}
    }

    if s.params.is_none() {
        s.errors.push(format!(
            "No legal divider setting reaches {} MHz from {} MHz.",
            num(fout, 4),
            num(fin, 4)
        ));
    } else {
        let ppm = s.error_ppm();
        if ppm.abs() > 1000.0 {
            s.warnings.push(format!(
                "Closest achievable output is {} MHz ({:+.2} %).",
                num(s.achieved_mhz, 4),
                ppm / 1e4
            ));
        }
    }
    s
}

/// Inputs of the PLL wizard.
#[derive(Clone, Debug, PartialEq)]
pub struct PllConfig {
    pub family: Family,
    pub name: String,
    pub fin_mhz: f64,
    pub fout_mhz: f64,
    pub hdl: Hdl,
    /// iCE40: reference comes straight from the PLL's package pin (SB_PLL40_PAD).
    pub use_pad: bool,
    /// Add an active-high `reset` input.
    pub reset_port: bool,
}

impl Default for PllConfig {
    fn default() -> Self {
        Self {
            family: Family::Ice40,
            name: "sys_pll".into(),
            fin_mhz: 12.0,
            fout_mhz: 48.0,
            hdl: Hdl::Verilog,
            use_pad: false,
            reset_port: false,
        }
    }
}

fn pll_default_freqs(f: Family) -> (f64, f64) {
    match f {
        Family::Ecp5 => (25.0, 100.0),
        _ => (12.0, 48.0),
    }
}

fn pll_presets(f: Family) -> &'static [(f64, f64)] {
    match f {
        Family::Ice40 => &[(12.0, 48.0), (12.0, 96.0), (16.0, 64.0), (25.0, 100.0)],
        Family::Ecp5 => &[(25.0, 100.0), (25.0, 125.0), (12.0, 48.0), (100.0, 200.0)],
        Family::MachXo2 => &[(12.0, 48.0), (12.0, 96.0), (25.0, 100.0), (50.0, 150.0)],
        Family::Nexus => &[],
    }
}

/// Generates the PLL wrapper. Fails with a user-facing message when the configuration
/// can't produce correct HDL.
pub fn generate_pll(cfg: &PllConfig, s: &PllSolution) -> Result<String, String> {
    validate_ident(&cfg.name)?;
    if let Some(e) = s.errors.first() {
        return Err(e.clone());
    }
    let Some(params) = s.params else {
        return Err("No PLL solution.".into());
    };
    let name = cfg.name.as_str();
    let header_info = format!(
        "{} MHz in -> {} MHz out (VCO {} MHz, PFD {} MHz, error {:+.0} ppm)",
        num(s.fin_mhz, 4),
        num(s.achieved_mhz, 4),
        num(s.vco_mhz, 3),
        num(s.pfd_mhz, 4),
        s.error_ppm()
    );
    let fin_attr = num(s.fin_mhz, 4);
    let fout_attr = num(s.achieved_mhz, 4);
    let vhdl = cfg.hdl == Hdl::Vhdl;
    match (cfg.family, params) {
        (Family::Ice40, PllParams::Ice40 { divr, divf, divq, filter_range }) => {
            let prim = if cfg.use_pad { "SB_PLL40_PAD" } else { "SB_PLL40_CORE" };
            let in_port = if cfg.use_pad { "PACKAGEPIN" } else { "REFERENCECLK" };
            let pad_note = if cfg.use_pad {
                "-- clk_in must be the package pin wired to this PLL's reference input.\n"
            } else {
                ""
            };
            if vhdl {
                let tpl = r#"-- @NAME@: iCE40 PLL (@PRIM@), @INFO@
-- Generated by LogicRook Studio.
@PADNOTE@library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    port (
        clk_in  : in  std_logic;
@RSTPORT@        clk_out : out std_logic;
        locked  : out std_logic
    );
end entity;

architecture rtl of @NAME@ is
    component @PRIM@ is
        generic (
            FEEDBACK_PATH : string                       := "SIMPLE";
            DIVR          : std_logic_vector(3 downto 0) := "0000";
            DIVF          : std_logic_vector(6 downto 0) := "0000000";
            DIVQ          : std_logic_vector(2 downto 0) := "000";
            FILTER_RANGE  : std_logic_vector(2 downto 0) := "000"
        );
        port (
            @INPORT@ : in  std_logic;
            PLLOUTCORE   : out std_logic;
            PLLOUTGLOBAL : out std_logic;
            LOCK         : out std_logic;
            BYPASS       : in  std_logic;
            RESETB       : in  std_logic
        );
    end component;

    signal resetb : std_logic;
begin
    resetb <= @RESETB@;

    pll_inst : @PRIM@
        generic map (
            FEEDBACK_PATH => "SIMPLE",
            DIVR          => "@DIVR@",
            DIVF          => "@DIVF@",
            DIVQ          => "@DIVQ@",
            FILTER_RANGE  => "@FR@"
        )
        port map (
            @INPORT@ => clk_in,
            PLLOUTCORE   => open,
            PLLOUTGLOBAL => clk_out,
            LOCK         => locked,
            BYPASS       => '0',
            RESETB       => resetb
        );
end architecture;
"#;
                Ok(fill(
                    tpl,
                    &[
                        ("NAME", name.into()),
                        ("PRIM", prim.into()),
                        ("INFO", header_info),
                        ("PADNOTE", pad_note.into()),
                        ("INPORT", format!("{in_port:<12}")),
                        ("RSTPORT", if cfg.reset_port { "        reset   : in  std_logic;  -- active high\n".into() } else { String::new() }),
                        ("RESETB", if cfg.reset_port { "not reset".into() } else { "'1'".into() }),
                        ("DIVR", format!("{divr:04b}")),
                        ("DIVF", format!("{divf:07b}")),
                        ("DIVQ", format!("{divq:03b}")),
                        ("FR", format!("{filter_range:03b}")),
                    ],
                ))
            } else {
                let tpl = r#"// @NAME@: iCE40 PLL (@PRIM@), @INFO@
// Generated by LogicRook Studio.
@PADNOTE@module @NAME@ (
    input  wire clk_in,
@RSTPORT@    output wire clk_out,
    output wire locked
);
    @PRIM@ #(
        .FEEDBACK_PATH("SIMPLE"),
        .DIVR(4'b@DIVR@),
        .DIVF(7'b@DIVF@),
        .DIVQ(3'b@DIVQ@),
        .FILTER_RANGE(3'b@FR@)
    ) pll_inst (
        .@INPORT@(clk_in),
        .PLLOUTGLOBAL(clk_out),
        .LOCK(locked),
        .BYPASS(1'b0),
        .RESETB(@RESETB@)
    );
endmodule
"#;
                Ok(fill(
                    tpl,
                    &[
                        ("NAME", name.into()),
                        ("PRIM", prim.into()),
                        ("INFO", header_info),
                        ("PADNOTE", pad_note.replace("--", "//")),
                        ("INPORT", in_port.into()),
                        ("RSTPORT", if cfg.reset_port { "    input  wire reset,   // active high\n".into() } else { String::new() }),
                        ("RESETB", if cfg.reset_port { "~reset".into() } else { "1'b1".into() }),
                        ("DIVR", format!("{divr:04b}")),
                        ("DIVF", format!("{divf:07b}")),
                        ("DIVQ", format!("{divq:03b}")),
                        ("FR", format!("{filter_range:03b}")),
                    ],
                ))
            }
        }
        (Family::Ecp5, PllParams::Ehx { clki_div, clkfb_div, clkop_div }) => {
            let vars = vec![
                ("NAME", name.to_string()),
                ("INFO", header_info),
                ("FIN", fin_attr),
                ("FOUT", fout_attr),
                ("CLKI", clki_div.to_string()),
                ("CLKFB", clkfb_div.to_string()),
                ("CLKOP", clkop_div.to_string()),
                ("CPHASE", (clkop_div - 1).to_string()),
                ("RSTENA", if cfg.reset_port { "ENABLED".into() } else { "DISABLED".into() }),
            ];
            if vhdl {
                let tpl = r#"-- @NAME@: ECP5 PLL (EHXPLLL), @INFO@
-- Generated by LogicRook Studio.
library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    port (
        clk_in  : in  std_logic;
@RSTPORT@        clk_out : out std_logic;
        locked  : out std_logic
    );
end entity;

architecture rtl of @NAME@ is
    component EHXPLLL is
        generic (
            CLKI_DIV        : integer := 1;
            CLKFB_DIV       : integer := 1;
            CLKOP_DIV       : integer := 8;
            CLKOP_ENABLE    : string  := "ENABLED";
            CLKOP_CPHASE    : integer := 0;
            CLKOP_FPHASE    : integer := 0;
            FEEDBK_PATH     : string  := "CLKOP";
            OUTDIVIDER_MUXA : string  := "DIVA";
            OUTDIVIDER_MUXB : string  := "DIVB";
            OUTDIVIDER_MUXC : string  := "DIVC";
            OUTDIVIDER_MUXD : string  := "DIVD";
            STDBY_ENABLE    : string  := "DISABLED";
            DPHASE_SOURCE   : string  := "DISABLED";
            PLLRST_ENA      : string  := "DISABLED";
            INTFB_WAKE      : string  := "DISABLED"
        );
        port (
            CLKI         : in  std_logic;
            CLKFB        : in  std_logic;
            PHASESEL1    : in  std_logic;
            PHASESEL0    : in  std_logic;
            PHASEDIR     : in  std_logic;
            PHASESTEP    : in  std_logic;
            PHASELOADREG : in  std_logic;
            STDBY        : in  std_logic;
            PLLWAKESYNC  : in  std_logic;
            RST          : in  std_logic;
            ENCLKOP      : in  std_logic;
            CLKOP        : out std_logic;
            LOCK         : out std_logic
        );
    end component;

    signal clkop : std_logic;
    signal pll_rst : std_logic;

    attribute FREQUENCY_PIN_CLKI : string;
    attribute FREQUENCY_PIN_CLKOP : string;
    attribute ICP_CURRENT : string;
    attribute LPF_RESISTOR : string;
    attribute MFG_ENABLE_FILTEROPAMP : string;
    attribute MFG_GMCREF_SEL : string;
    attribute FREQUENCY_PIN_CLKI of pll_inst : label is "@FIN@";
    attribute FREQUENCY_PIN_CLKOP of pll_inst : label is "@FOUT@";
    attribute ICP_CURRENT of pll_inst : label is "12";
    attribute LPF_RESISTOR of pll_inst : label is "8";
    attribute MFG_ENABLE_FILTEROPAMP of pll_inst : label is "1";
    attribute MFG_GMCREF_SEL of pll_inst : label is "2";
begin
    pll_rst <= @RST@;

    pll_inst : EHXPLLL
        generic map (
            CLKI_DIV        => @CLKI@,
            CLKFB_DIV       => @CLKFB@,
            CLKOP_DIV       => @CLKOP@,
            CLKOP_ENABLE    => "ENABLED",
            CLKOP_CPHASE    => @CPHASE@,
            CLKOP_FPHASE    => 0,
            FEEDBK_PATH     => "CLKOP",
            OUTDIVIDER_MUXA => "DIVA",
            OUTDIVIDER_MUXB => "DIVB",
            OUTDIVIDER_MUXC => "DIVC",
            OUTDIVIDER_MUXD => "DIVD",
            STDBY_ENABLE    => "DISABLED",
            DPHASE_SOURCE   => "DISABLED",
            PLLRST_ENA      => "@RSTENA@",
            INTFB_WAKE      => "DISABLED"
        )
        port map (
            CLKI         => clk_in,
            CLKFB        => clkop,
            PHASESEL1    => '0',
            PHASESEL0    => '0',
            PHASEDIR     => '1',
            PHASESTEP    => '1',
            PHASELOADREG => '1',
            STDBY        => '0',
            PLLWAKESYNC  => '0',
            RST          => pll_rst,
            ENCLKOP      => '0',
            CLKOP        => clkop,
            LOCK         => locked
        );

    clk_out <= clkop;
end architecture;
"#;
                let mut v = vars;
                v.push(("RSTPORT", if cfg.reset_port { "        reset   : in  std_logic;  -- active high\n".into() } else { String::new() }));
                v.push(("RST", if cfg.reset_port { "reset".into() } else { "'0'".into() }));
                Ok(fill(tpl, &v))
            } else {
                let tpl = r#"// @NAME@: ECP5 PLL (EHXPLLL), @INFO@
// Generated by LogicRook Studio.
module @NAME@ (
    input  wire clk_in,
@RSTPORT@    output wire clk_out,
    output wire locked
);
    wire clkop;

    (* FREQUENCY_PIN_CLKI = "@FIN@" *)
    (* FREQUENCY_PIN_CLKOP = "@FOUT@" *)
    (* ICP_CURRENT = "12" *) (* LPF_RESISTOR = "8" *) (* MFG_ENABLE_FILTEROPAMP = "1" *) (* MFG_GMCREF_SEL = "2" *)
    EHXPLLL #(
        .PLLRST_ENA("@RSTENA@"),
        .INTFB_WAKE("DISABLED"),
        .STDBY_ENABLE("DISABLED"),
        .DPHASE_SOURCE("DISABLED"),
        .OUTDIVIDER_MUXA("DIVA"),
        .OUTDIVIDER_MUXB("DIVB"),
        .OUTDIVIDER_MUXC("DIVC"),
        .OUTDIVIDER_MUXD("DIVD"),
        .CLKI_DIV(@CLKI@),
        .CLKFB_DIV(@CLKFB@),
        .CLKOP_ENABLE("ENABLED"),
        .CLKOP_DIV(@CLKOP@),
        .CLKOP_CPHASE(@CPHASE@),
        .CLKOP_FPHASE(0),
        .FEEDBK_PATH("CLKOP")
    ) pll_inst (
        .CLKI(clk_in),
        .CLKFB(clkop),
        .CLKOP(clkop),
        .RST(@RST@),
        .STDBY(1'b0),
        .PHASESEL0(1'b0),
        .PHASESEL1(1'b0),
        .PHASEDIR(1'b1),
        .PHASESTEP(1'b1),
        .PHASELOADREG(1'b1),
        .PLLWAKESYNC(1'b0),
        .ENCLKOP(1'b0),
        .LOCK(locked)
    );

    assign clk_out = clkop;
endmodule
"#;
                let mut v = vars;
                v.push(("RSTPORT", if cfg.reset_port { "    input  wire reset,   // active high\n".into() } else { String::new() }));
                v.push(("RST", if cfg.reset_port { "reset".into() } else { "1'b0".into() }));
                Ok(fill(tpl, &v))
            }
        }
        (Family::MachXo2, PllParams::Ehx { clki_div, clkfb_div, clkop_div }) => {
            let vars = vec![
                ("NAME", name.to_string()),
                ("INFO", header_info),
                ("FIN", fin_attr),
                ("FOUT", fout_attr),
                ("CLKI", clki_div.to_string()),
                ("CLKFB", clkfb_div.to_string()),
                ("CLKOP", clkop_div.to_string()),
                ("CPHASE", (clkop_div - 1).to_string()),
                ("RSTENA", if cfg.reset_port { "ENABLED".into() } else { "DISABLED".into() }),
            ];
            if vhdl {
                let tpl = r#"-- @NAME@: MachXO2/3 PLL (EHXPLLJ), @INFO@
-- Generated by LogicRook Studio.
library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    port (
        clk_in  : in  std_logic;
@RSTPORT@        clk_out : out std_logic;
        locked  : out std_logic
    );
end entity;

architecture rtl of @NAME@ is
    component EHXPLLJ is
        generic (
            CLKI_DIV      : integer := 1;
            CLKFB_DIV     : integer := 1;
            CLKOP_DIV     : integer := 8;
            CLKOP_ENABLE  : string  := "ENABLED";
            CLKOS_ENABLE  : string  := "ENABLED";
            CLKOS2_ENABLE : string  := "ENABLED";
            CLKOS3_ENABLE : string  := "ENABLED";
            CLKOP_CPHASE  : integer := 0;
            CLKOP_FPHASE  : integer := 0;
            FEEDBK_PATH   : string  := "CLKOP";
            FRACN_ENABLE  : string  := "DISABLED";
            FRACN_DIV     : integer := 0;
            PLL_USE_WB    : string  := "DISABLED";
            STDBY_ENABLE  : string  := "DISABLED";
            DPHASE_SOURCE : string  := "DISABLED";
            PLLRST_ENA    : string  := "DISABLED";
            MRST_ENA      : string  := "DISABLED";
            DCRST_ENA     : string  := "DISABLED";
            DDRST_ENA     : string  := "DISABLED";
            INTFB_WAKE    : string  := "DISABLED"
        );
        port (
            CLKI        : in  std_logic;
            CLKFB       : in  std_logic;
            PHASESEL1   : in  std_logic;
            PHASESEL0   : in  std_logic;
            PHASEDIR    : in  std_logic;
            PHASESTEP   : in  std_logic;
            LOADREG     : in  std_logic;
            STDBY       : in  std_logic;
            PLLWAKESYNC : in  std_logic;
            RST         : in  std_logic;
            RESETM      : in  std_logic;
            RESETC      : in  std_logic;
            RESETD      : in  std_logic;
            ENCLKOP     : in  std_logic;
            ENCLKOS     : in  std_logic;
            ENCLKOS2    : in  std_logic;
            ENCLKOS3    : in  std_logic;
            CLKOP       : out std_logic;
            LOCK        : out std_logic
        );
    end component;

    signal clkop : std_logic;
    signal pll_rst : std_logic;

    attribute FREQUENCY_PIN_CLKI : string;
    attribute FREQUENCY_PIN_CLKOP : string;
    attribute FREQUENCY_PIN_CLKI of pll_inst : label is "@FIN@";
    attribute FREQUENCY_PIN_CLKOP of pll_inst : label is "@FOUT@";
begin
    pll_rst <= @RST@;

    pll_inst : EHXPLLJ
        generic map (
            CLKI_DIV      => @CLKI@,
            CLKFB_DIV     => @CLKFB@,
            CLKOP_DIV     => @CLKOP@,
            CLKOP_ENABLE  => "ENABLED",
            CLKOS_ENABLE  => "DISABLED",
            CLKOS2_ENABLE => "DISABLED",
            CLKOS3_ENABLE => "DISABLED",
            CLKOP_CPHASE  => @CPHASE@,
            CLKOP_FPHASE  => 0,
            FEEDBK_PATH   => "CLKOP",
            FRACN_ENABLE  => "DISABLED",
            FRACN_DIV     => 0,
            PLL_USE_WB    => "DISABLED",
            STDBY_ENABLE  => "DISABLED",
            DPHASE_SOURCE => "DISABLED",
            PLLRST_ENA    => "@RSTENA@",
            MRST_ENA      => "DISABLED",
            DCRST_ENA     => "DISABLED",
            DDRST_ENA     => "DISABLED",
            INTFB_WAKE    => "DISABLED"
        )
        port map (
            CLKI        => clk_in,
            CLKFB       => clkop,
            PHASESEL1   => '0',
            PHASESEL0   => '0',
            PHASEDIR    => '0',
            PHASESTEP   => '0',
            LOADREG     => '0',
            STDBY       => '0',
            PLLWAKESYNC => '0',
            RST         => pll_rst,
            RESETM      => '0',
            RESETC      => '0',
            RESETD      => '0',
            ENCLKOP     => '0',
            ENCLKOS     => '0',
            ENCLKOS2    => '0',
            ENCLKOS3    => '0',
            CLKOP       => clkop,
            LOCK        => locked
        );

    clk_out <= clkop;
end architecture;
"#;
                let mut v = vars;
                v.push(("RSTPORT", if cfg.reset_port { "        reset   : in  std_logic;  -- active high\n".into() } else { String::new() }));
                v.push(("RST", if cfg.reset_port { "reset".into() } else { "'0'".into() }));
                Ok(fill(tpl, &v))
            } else {
                let tpl = r#"// @NAME@: MachXO2/3 PLL (EHXPLLJ), @INFO@
// Generated by LogicRook Studio.
module @NAME@ (
    input  wire clk_in,
@RSTPORT@    output wire clk_out,
    output wire locked
);
    wire clkop;

    (* FREQUENCY_PIN_CLKI = "@FIN@" *)
    (* FREQUENCY_PIN_CLKOP = "@FOUT@" *)
    EHXPLLJ #(
        .CLKI_DIV(@CLKI@),
        .CLKFB_DIV(@CLKFB@),
        .CLKOP_DIV(@CLKOP@),
        .CLKOP_ENABLE("ENABLED"),
        .CLKOS_ENABLE("DISABLED"),
        .CLKOS2_ENABLE("DISABLED"),
        .CLKOS3_ENABLE("DISABLED"),
        .CLKOP_CPHASE(@CPHASE@),
        .CLKOP_FPHASE(0),
        .FEEDBK_PATH("CLKOP"),
        .FRACN_ENABLE("DISABLED"),
        .FRACN_DIV(0),
        .PLL_USE_WB("DISABLED"),
        .STDBY_ENABLE("DISABLED"),
        .DPHASE_SOURCE("DISABLED"),
        .PLLRST_ENA("@RSTENA@"),
        .MRST_ENA("DISABLED"),
        .DCRST_ENA("DISABLED"),
        .DDRST_ENA("DISABLED"),
        .INTFB_WAKE("DISABLED")
    ) pll_inst (
        .CLKI(clk_in),
        .CLKFB(clkop),
        .CLKOP(clkop),
        .LOCK(locked),
        .RST(@RST@),
        .STDBY(1'b0),
        .RESETM(1'b0),
        .RESETC(1'b0),
        .RESETD(1'b0),
        .PHASESEL0(1'b0),
        .PHASESEL1(1'b0),
        .PHASEDIR(1'b0),
        .PHASESTEP(1'b0),
        .LOADREG(1'b0),
        .PLLWAKESYNC(1'b0),
        .ENCLKOP(1'b0),
        .ENCLKOS(1'b0),
        .ENCLKOS2(1'b0),
        .ENCLKOS3(1'b0)
        // The Wishbone ports (PLLCLK, PLLRST, PLLSTB, PLLWE, ...) stay unconnected: PLL_USE_WB is disabled.
    );

    assign clk_out = clkop;
endmodule
"#;
                let mut v = vars;
                v.push(("RSTPORT", if cfg.reset_port { "    input  wire reset,   // active high\n".into() } else { String::new() }));
                v.push(("RST", if cfg.reset_port { "reset".into() } else { "1'b0".into() }));
                Ok(fill(tpl, &v))
            }
        }
        (Family::Nexus, _) => Err(NEXUS_PLL_MSG.into()),
        _ => Err("Internal mismatch between family and PLL parameters.".into()),
    }
}

// =============================================================================================
// IP cores
// =============================================================================================

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum IpKind {
    #[default]
    SyncFifo,
    DualPortRam,
    Uart,
    SpiMaster,
    I2cMaster,
    Debouncer,
    Pwm,
    ResetSync,
}

impl IpKind {
    pub const ALL: [IpKind; 8] = [
        IpKind::SyncFifo,
        IpKind::DualPortRam,
        IpKind::Uart,
        IpKind::SpiMaster,
        IpKind::I2cMaster,
        IpKind::Debouncer,
        IpKind::Pwm,
        IpKind::ResetSync,
    ];

    pub fn label(self) -> &'static str {
        match self {
            IpKind::SyncFifo => "Synchronous FIFO",
            IpKind::DualPortRam => "Dual-port RAM",
            IpKind::Uart => "UART",
            IpKind::SpiMaster => "SPI master",
            IpKind::I2cMaster => "I2C master",
            IpKind::Debouncer => "Button debouncer",
            IpKind::Pwm => "PWM generator",
            IpKind::ResetSync => "Reset synchronizer",
        }
    }

    pub fn desc(self) -> &'static str {
        match self {
            IpKind::SyncFifo => "Single-clock FIFO with full, empty and fill count.",
            IpKind::DualPortRam => "One write port, one registered read port. Maps to block RAM.",
            IpKind::Uart => "8N1 transmitter and receiver with framing-error detection.",
            IpKind::SpiMaster => "SPI modes 0–3, MSB first, programmable clock divider.",
            IpKind::I2cMaster => "Single-byte write or read with ACK checking.",
            IpKind::Debouncer => "Synchronizes a switch input, filters bounce, flags edges.",
            IpKind::Pwm => "Multi-channel PWM with 0–100 % duty control.",
            IpKind::ResetSync => "Asserts asynchronously, releases synchronously.",
        }
    }

    pub fn default_name(self) -> &'static str {
        match self {
            IpKind::SyncFifo => "sync_fifo",
            IpKind::DualPortRam => "dp_ram",
            IpKind::Uart => "uart",
            IpKind::SpiMaster => "spi_master",
            IpKind::I2cMaster => "i2c_master",
            IpKind::Debouncer => "debouncer",
            IpKind::Pwm => "pwm",
            IpKind::ResetSync => "reset_sync",
        }
    }
}

/// Inputs of the IP core generator. Only the fields relevant to `kind` are used.
#[derive(Clone, Debug, PartialEq)]
pub struct IpConfig {
    pub kind: IpKind,
    pub name: String,
    pub hdl: Hdl,
    /// FIFO / RAM word width, SPI word width.
    pub data_width: usize,
    /// FIFO / RAM depth in words (power of two).
    pub depth: usize,
    pub clk_mhz: f64,
    pub baud: u32,
    /// SPI mode 0..=3 (CPOL = bit 1, CPHA = bit 0).
    pub spi_mode: u8,
    pub sclk_mhz: f64,
    pub i2c_khz: u32,
    pub pwm_bits: usize,
    pub channels: usize,
    pub stages: usize,
    pub debounce_ms: u32,
    /// RAM initialisation file (`$readmemh` format), empty for none.
    pub init_file: String,
}

impl Default for IpConfig {
    fn default() -> Self {
        Self {
            kind: IpKind::SyncFifo,
            name: IpKind::SyncFifo.default_name().into(),
            hdl: Hdl::Verilog,
            data_width: 8,
            depth: 512,
            clk_mhz: 48.0,
            baud: 115_200,
            spi_mode: 0,
            sclk_mhz: 1.0,
            i2c_khz: 100,
            pwm_bits: 8,
            channels: 1,
            stages: 2,
            debounce_ms: 10,
            init_file: String::new(),
        }
    }
}

/// Generated core plus parameter notes for the UI (actual baud rate etc.).
#[derive(Clone, Debug, PartialEq)]
pub struct IpOutput {
    pub code: String,
    pub notes: Vec<(Status, String)>,
}

fn clog2(n: usize) -> usize {
    let mut b = 0;
    while (1usize << b) < n {
        b += 1;
    }
    b
}

pub fn generate_ip(cfg: &IpConfig) -> Result<IpOutput, String> {
    validate_ident(&cfg.name)?;
    let name = cfg.name.clone();
    let vhdl = cfg.hdl == Hdl::Vhdl;
    let mut notes: Vec<(Status, String)> = Vec::new();
    let clk_hz = cfg.clk_mhz * 1e6;
    let needs_clk = matches!(cfg.kind, IpKind::Uart | IpKind::SpiMaster | IpKind::I2cMaster | IpKind::Debouncer | IpKind::Pwm);
    if needs_clk && !(1.0..=500.0).contains(&cfg.clk_mhz) {
        return Err("Clock frequency must be between 1 and 500 MHz.".into());
    }
    let code = match cfg.kind {
        IpKind::SyncFifo | IpKind::DualPortRam => {
            let w = cfg.data_width;
            if !(1..=72).contains(&w) {
                return Err("Width must be 1–72 bits.".into());
            }
            if !cfg.depth.is_power_of_two() || cfg.depth < 4 {
                return Err("Depth must be a power of two.".into());
            }
            let aw = clog2(cfg.depth);
            let vars = vec![
                ("NAME", name.clone()),
                ("W", w.to_string()),
                ("AW", aw.to_string()),
                ("DEPTH", cfg.depth.to_string()),
            ];
            if cfg.kind == IpKind::SyncFifo {
                fill(if vhdl { FIFO_VHDL } else { FIFO_V }, &vars)
            } else {
                let init = if cfg.init_file.trim().is_empty() {
                    None
                } else {
                    match sanitize_file_name(&cfg.init_file, &["hex", "mem"]) {
                        Some(f) => Some(f),
                        None => return Err("Enter a valid initialisation file name.".into()),
                    }
                };
                let mut v = vars;
                if vhdl {
                    match &init {
                        Some(f) => {
                            v.push(("TEXTIO", "use std.textio.all;\n".into()));
                            v.push(("INITFN", RAM_VHDL_INITFN.into()));
                            v.push(("INITVAL", format!(" := load_hex(\"{f}\")")));
                            v.push(("INITNOTE", format!("-- Initial contents are read from {f} (one hex word per line).\n")));
                        }
                        None => {
                            v.push(("TEXTIO", String::new()));
                            v.push(("INITFN", String::new()));
                            v.push(("INITVAL", String::new()));
                            v.push(("INITNOTE", String::new()));
                        }
                    }
                    fill(RAM_VHDL, &v)
                } else {
                    v.push((
                        "INIT",
                        match &init {
                            Some(f) => format!("\n    initial $readmemh(\"{f}\", mem);\n"),
                            None => String::new(),
                        },
                    ));
                    fill(RAM_V, &v)
                }
            }
        }
        IpKind::Uart => {
            if cfg.baud < 300 {
                return Err("Baud rate must be at least 300.".into());
            }
            let div = (clk_hz / cfg.baud as f64).round() as u64;
            if div < 8 {
                return Err(format!(
                    "A {} MHz clock is too slow for {} baud (needs at least 8 clocks per bit).",
                    num(cfg.clk_mhz, 3),
                    cfg.baud
                ));
            }
            let actual = clk_hz / div as f64;
            let err = (actual - cfg.baud as f64) / cfg.baud as f64 * 100.0;
            let st = if err.abs() > 2.0 { Status::Warn } else { Status::Info };
            notes.push((st, format!("Actual baud rate {} ({:+.2} %), {} clocks per bit.", num(actual, 0), err, div)));
            if err.abs() > 2.0 {
                notes.push((Status::Warn, "Baud error above 2 % may cause receive errors.".into()));
            }
            fill(
                if vhdl { UART_VHDL } else { UART_V },
                &[
                    ("NAME", name.clone()),
                    ("DIV", div.to_string()),
                    ("CLK", num(cfg.clk_mhz, 4)),
                    ("BAUD", cfg.baud.to_string()),
                    ("ACT", num(actual, 0)),
                ],
            )
        }
        IpKind::SpiMaster => {
            let w = cfg.data_width;
            if !(4..=32).contains(&w) {
                return Err("Word width must be 4–32 bits.".into());
            }
            if !(cfg.sclk_mhz > 0.0) {
                return Err("Enter an SCLK frequency.".into());
            }
            let half = (clk_hz / (2.0 * cfg.sclk_mhz * 1e6)).round().max(1.0) as u64;
            let actual = clk_hz / (2.0 * half as f64) / 1e6;
            notes.push((Status::Info, format!("Actual SCLK {} MHz (divider {}).", num(actual, 4), 2 * half)));
            if (actual - cfg.sclk_mhz).abs() / cfg.sclk_mhz > 0.05 {
                notes.push((Status::Warn, format!("SCLK differs from the requested {} MHz.", num(cfg.sclk_mhz, 4))));
            }
            let mode = cfg.spi_mode.min(3);
            let cpol = (mode >> 1) & 1;
            let cpha = mode & 1;
            fill(
                if vhdl { SPI_VHDL } else { SPI_V },
                &[
                    ("NAME", name.clone()),
                    ("W", w.to_string()),
                    ("HALF", half.to_string()),
                    ("MODE", mode.to_string()),
                    ("CPOL", cpol.to_string()),
                    ("CPHA", cpha.to_string()),
                    ("SCLK", format!("{} MHz", num(actual, 4))),
                ],
            )
        }
        IpKind::I2cMaster => {
            let f = cfg.i2c_khz.clamp(10, 1000) as f64 * 1e3;
            let q = (clk_hz / (4.0 * f)).round().max(2.0) as u64;
            let actual = clk_hz / (4.0 * q as f64) / 1e3;
            notes.push((Status::Info, format!("Actual SCL {} kHz.", num(actual, 2))));
            if actual > cfg.i2c_khz as f64 * 1.01 {
                notes.push((Status::Warn, "SCL is faster than requested; raise the clock frequency.".into()));
            }
            fill(
                if vhdl { I2C_VHDL } else { I2C_V },
                &[
                    ("NAME", name.clone()),
                    ("Q", q.to_string()),
                    ("CLK", num(cfg.clk_mhz, 4)),
                    ("SCL", format!("{} kHz", num(actual, 2))),
                ],
            )
        }
        IpKind::Debouncer => {
            if !(1..=1000).contains(&cfg.debounce_ms) {
                return Err("Debounce time must be 1–1000 ms.".into());
            }
            let ticks = (cfg.clk_mhz * 1000.0 * cfg.debounce_ms as f64).round().max(2.0) as u64;
            fill(
                if vhdl { DEBOUNCE_VHDL } else { DEBOUNCE_V },
                &[
                    ("NAME", name.clone()),
                    ("TICKS", ticks.to_string()),
                    ("MS", cfg.debounce_ms.to_string()),
                    ("CLK", num(cfg.clk_mhz, 4)),
                ],
            )
        }
        IpKind::Pwm => {
            let bits = cfg.pwm_bits;
            if !(2..=16).contains(&bits) {
                return Err("Resolution must be 2–16 bits.".into());
            }
            if !(1..=32).contains(&cfg.channels) {
                return Err("Use 1–32 channels.".into());
            }
            let steps = (1u64 << bits) - 1;
            let fpwm = clk_hz / steps as f64;
            let freq = if fpwm >= 1e6 {
                format!("{} MHz", num(fpwm / 1e6, 3))
            } else if fpwm >= 1e3 {
                format!("{} kHz", num(fpwm / 1e3, 3))
            } else {
                format!("{} Hz", num(fpwm, 2))
            };
            notes.push((Status::Info, format!("PWM frequency {freq}, {steps} duty steps.")));
            fill(
                if vhdl { PWM_VHDL } else { PWM_V },
                &[
                    ("NAME", name.clone()),
                    ("W", bits.to_string()),
                    ("CH", cfg.channels.to_string()),
                    ("FREQ", freq),
                    ("CLK", num(cfg.clk_mhz, 4)),
                    ("MAX", format!("{:X}", steps)),
                ],
            )
        }
        IpKind::ResetSync => {
            if !(2..=8).contains(&cfg.stages) {
                return Err("Use 2–8 stages.".into());
            }
            fill(
                if vhdl { RESET_VHDL } else { RESET_V },
                &[("NAME", name.clone()), ("ST", cfg.stages.to_string())],
            )
        }
    };
    Ok(IpOutput { code: crate::ip::with_ip_notice(code, vhdl), notes })
}

const FIFO_V: &str = r#"// @NAME@: synchronous FIFO, @W@-bit x @DEPTH@ words.
// Generated by LogicRook Studio.
// rd_data is valid on the clock cycle after a read is accepted (rd_en && !empty).
// Writes while full and reads while empty are ignored.
module @NAME@ #(
    parameter integer DATA_W = @W@,
    parameter integer ADDR_W = @AW@
) (
    input  wire              clk,
    input  wire              rst,      // synchronous, active high
    input  wire              wr_en,
    input  wire [DATA_W-1:0] wr_data,
    input  wire              rd_en,
    output reg  [DATA_W-1:0] rd_data,
    output wire              full,
    output wire              empty,
    output wire [ADDR_W:0]   count
);
    localparam integer DEPTH = 1 << ADDR_W;

    reg [DATA_W-1:0] mem [0:DEPTH-1];
    reg [ADDR_W:0]   wptr;
    reg [ADDR_W:0]   rptr;

    wire do_write = wr_en && !full;
    wire do_read  = rd_en && !empty;

    assign full  = (wptr[ADDR_W] != rptr[ADDR_W]) && (wptr[ADDR_W-1:0] == rptr[ADDR_W-1:0]);
    assign empty = (wptr == rptr);
    assign count = wptr - rptr;

    always @(posedge clk) begin
        if (do_write)
            mem[wptr[ADDR_W-1:0]] <= wr_data;
        if (do_read)
            rd_data <= mem[rptr[ADDR_W-1:0]];
    end

    always @(posedge clk) begin
        if (rst) begin
            wptr <= {(ADDR_W+1){1'b0}};
            rptr <= {(ADDR_W+1){1'b0}};
        end else begin
            if (do_write)
                wptr <= wptr + 1'b1;
            if (do_read)
                rptr <= rptr + 1'b1;
        end
    end
endmodule
"#;

const FIFO_VHDL: &str = r#"-- @NAME@: synchronous FIFO, @W@-bit x @DEPTH@ words.
-- Generated by LogicRook Studio.
-- rd_data is valid on the clock cycle after a read is accepted (rd_en = '1' and empty = '0').
-- Writes while full and reads while empty are ignored.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity @NAME@ is
    generic (
        DATA_W : positive := @W@;
        ADDR_W : positive := @AW@
    );
    port (
        clk     : in  std_logic;
        rst     : in  std_logic;  -- synchronous, active high
        wr_en   : in  std_logic;
        wr_data : in  std_logic_vector(DATA_W-1 downto 0);
        rd_en   : in  std_logic;
        rd_data : out std_logic_vector(DATA_W-1 downto 0);
        full    : out std_logic;
        empty   : out std_logic;
        count   : out std_logic_vector(ADDR_W downto 0)
    );
end entity;

architecture rtl of @NAME@ is
    type mem_t is array (0 to 2**ADDR_W-1) of std_logic_vector(DATA_W-1 downto 0);
    signal mem      : mem_t;
    signal wptr     : unsigned(ADDR_W downto 0) := (others => '0');
    signal rptr     : unsigned(ADDR_W downto 0) := (others => '0');
    signal is_full  : std_logic;
    signal is_empty : std_logic;
    signal do_write : std_logic;
    signal do_read  : std_logic;
begin
    is_full  <= '1' when wptr(ADDR_W) /= rptr(ADDR_W) and wptr(ADDR_W-1 downto 0) = rptr(ADDR_W-1 downto 0) else '0';
    is_empty <= '1' when wptr = rptr else '0';
    do_write <= wr_en and not is_full;
    do_read  <= rd_en and not is_empty;
    full     <= is_full;
    empty    <= is_empty;
    count    <= std_logic_vector(wptr - rptr);

    mem_proc : process(clk)
    begin
        if rising_edge(clk) then
            if do_write = '1' then
                mem(to_integer(wptr(ADDR_W-1 downto 0))) <= wr_data;
            end if;
            if do_read = '1' then
                rd_data <= mem(to_integer(rptr(ADDR_W-1 downto 0)));
            end if;
        end if;
    end process;

    ptr_proc : process(clk)
    begin
        if rising_edge(clk) then
            if rst = '1' then
                wptr <= (others => '0');
                rptr <= (others => '0');
            else
                if do_write = '1' then
                    wptr <= wptr + 1;
                end if;
                if do_read = '1' then
                    rptr <= rptr + 1;
                end if;
            end if;
        end if;
    end process;
end architecture;
"#;

const RAM_V: &str = r#"// @NAME@: simple dual-port RAM, @W@-bit x @DEPTH@ words.
// Generated by LogicRook Studio.
// One write port and one read port on the same clock. rdata is registered: it shows
// mem[raddr] one clock cycle after raddr is applied.
module @NAME@ #(
    parameter integer DATA_W = @W@,
    parameter integer ADDR_W = @AW@
) (
    input  wire              clk,
    input  wire              we,
    input  wire [ADDR_W-1:0] waddr,
    input  wire [DATA_W-1:0] wdata,
    input  wire [ADDR_W-1:0] raddr,
    output reg  [DATA_W-1:0] rdata
);
    reg [DATA_W-1:0] mem [0:(1<<ADDR_W)-1];
@INIT@
    always @(posedge clk) begin
        if (we)
            mem[waddr] <= wdata;
        rdata <= mem[raddr];
    end
endmodule
"#;

const RAM_VHDL: &str = r#"-- @NAME@: simple dual-port RAM, @W@-bit x @DEPTH@ words.
-- Generated by LogicRook Studio.
-- One write port and one read port on the same clock. rdata is registered: it shows
-- mem(raddr) one clock cycle after raddr is applied.
@INITNOTE@library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
@TEXTIO@
entity @NAME@ is
    generic (
        DATA_W : positive := @W@;
        ADDR_W : positive := @AW@
    );
    port (
        clk   : in  std_logic;
        we    : in  std_logic;
        waddr : in  std_logic_vector(ADDR_W-1 downto 0);
        wdata : in  std_logic_vector(DATA_W-1 downto 0);
        raddr : in  std_logic_vector(ADDR_W-1 downto 0);
        rdata : out std_logic_vector(DATA_W-1 downto 0)
    );
end entity;

architecture rtl of @NAME@ is
    type mem_t is array (0 to 2**ADDR_W-1) of std_logic_vector(DATA_W-1 downto 0);
@INITFN@
    signal mem : mem_t@INITVAL@;
begin
    process(clk)
    begin
        if rising_edge(clk) then
            if we = '1' then
                mem(to_integer(unsigned(waddr))) <= wdata;
            end if;
            rdata <= mem(to_integer(unsigned(raddr)));
        end if;
    end process;
end architecture;
"#;

const RAM_VHDL_INITFN: &str = r#"
    impure function load_hex(path : string) return mem_t is
        file f     : text open read_mode is path;
        variable l : line;
        variable v : std_logic_vector(DATA_W-1 downto 0);
        variable m : mem_t := (others => (others => '0'));
    begin
        for i in mem_t'range loop
            exit when endfile(f);
            readline(f, l);
            hread(l, v);
            m(i) := v;
        end loop;
        return m;
    end function;
"#;

const UART_V: &str = r#"// @NAME@: 8N1 UART transmitter and receiver.
// Generated by LogicRook Studio. @CLK@ MHz clock, @BAUD@ baud (actual @ACT@).
// tx_start is accepted while tx_busy is low. rx_valid and rx_error pulse for one clock.
// rx_error flags a missing stop bit (framing error).
module @NAME@ #(
    parameter integer CLK_DIV = @DIV@   // clocks per bit
) (
    input  wire       clk,
    input  wire       rst,        // synchronous, active high
    input  wire       tx_start,
    input  wire [7:0] tx_data,
    output reg        tx_busy,
    output reg        tx,
    input  wire       rx,
    output reg  [7:0] rx_data,
    output reg        rx_valid,
    output reg        rx_error
);
    localparam integer CW = $clog2(CLK_DIV + 1);

    // Transmitter: start bit, 8 data bits LSB first, stop bit.
    reg [CW-1:0] tx_cnt;
    reg [3:0]    tx_bit;
    reg [8:0]    tx_shift;

    always @(posedge clk) begin
        if (rst) begin
            tx       <= 1'b1;
            tx_busy  <= 1'b0;
            tx_cnt   <= {CW{1'b0}};
            tx_bit   <= 4'd0;
            tx_shift <= 9'h1FF;
        end else if (!tx_busy) begin
            if (tx_start) begin
                tx       <= 1'b0;
                tx_busy  <= 1'b1;
                tx_shift <= {1'b1, tx_data};
                tx_cnt   <= {CW{1'b0}};
                tx_bit   <= 4'd0;
            end
        end else if (tx_cnt == CLK_DIV - 1) begin
            tx_cnt <= {CW{1'b0}};
            if (tx_bit == 4'd9) begin
                tx_busy <= 1'b0;
                tx      <= 1'b1;
            end else begin
                tx       <= tx_shift[0];
                tx_shift <= {1'b1, tx_shift[8:1]};
                tx_bit   <= tx_bit + 4'd1;
            end
        end else begin
            tx_cnt <= tx_cnt + 1'b1;
        end
    end

    // Receiver: two-flop synchronizer, mid-bit sampling, start and stop bit checks.
    localparam [2:0] RXS_IDLE = 3'd0, RXS_START = 3'd1, RXS_DATA = 3'd2, RXS_STOP = 3'd3, RXS_WAIT = 3'd4;

    reg [1:0]    rx_sync;
    reg [2:0]    rx_state;
    reg [CW-1:0] rx_cnt;
    reg [2:0]    rx_bit;
    reg [7:0]    rx_shift;
    wire         rx_s = rx_sync[1];

    always @(posedge clk) begin
        if (rst) begin
            rx_sync  <= 2'b11;
            rx_state <= RXS_IDLE;
            rx_cnt   <= {CW{1'b0}};
            rx_bit   <= 3'd0;
            rx_shift <= 8'd0;
            rx_data  <= 8'd0;
            rx_valid <= 1'b0;
            rx_error <= 1'b0;
        end else begin
            rx_sync  <= {rx_sync[0], rx};
            rx_valid <= 1'b0;
            rx_error <= 1'b0;
            case (rx_state)
                RXS_IDLE: begin
                    if (!rx_s) begin
                        rx_cnt   <= CLK_DIV / 2;
                        rx_state <= RXS_START;
                    end
                end
                RXS_START: begin
                    if (rx_cnt == 0) begin
                        if (!rx_s) begin
                            rx_cnt   <= CLK_DIV - 1;
                            rx_bit   <= 3'd0;
                            rx_state <= RXS_DATA;
                        end else begin
                            rx_state <= RXS_IDLE;   // glitch, not a start bit
                        end
                    end else begin
                        rx_cnt <= rx_cnt - 1'b1;
                    end
                end
                RXS_DATA: begin
                    if (rx_cnt == 0) begin
                        rx_shift <= {rx_s, rx_shift[7:1]};
                        rx_cnt   <= CLK_DIV - 1;
                        if (rx_bit == 3'd7)
                            rx_state <= RXS_STOP;
                        else
                            rx_bit <= rx_bit + 3'd1;
                    end else begin
                        rx_cnt <= rx_cnt - 1'b1;
                    end
                end
                RXS_STOP: begin
                    if (rx_cnt == 0) begin
                        if (rx_s) begin
                            rx_data  <= rx_shift;
                            rx_valid <= 1'b1;
                            rx_state <= RXS_IDLE;
                        end else begin
                            rx_error <= 1'b1;
                            rx_state <= RXS_WAIT;
                        end
                    end else begin
                        rx_cnt <= rx_cnt - 1'b1;
                    end
                end
                default: begin
                    if (rx_s)                     // wait for the line to return to idle
                        rx_state <= RXS_IDLE;
                end
            endcase
        end
    end
endmodule
"#;

const UART_VHDL: &str = r#"-- @NAME@: 8N1 UART transmitter and receiver.
-- Generated by LogicRook Studio. @CLK@ MHz clock, @BAUD@ baud (actual @ACT@).
-- tx_start is accepted while tx_busy is low. rx_valid and rx_error pulse for one clock.
-- rx_error flags a missing stop bit (framing error).
library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    generic (
        CLK_DIV : positive := @DIV@  -- clocks per bit
    );
    port (
        clk      : in  std_logic;
        rst      : in  std_logic;  -- synchronous, active high
        tx_start : in  std_logic;
        tx_data  : in  std_logic_vector(7 downto 0);
        tx_busy  : out std_logic;
        tx       : out std_logic;
        rx       : in  std_logic;
        rx_data  : out std_logic_vector(7 downto 0);
        rx_valid : out std_logic;
        rx_error : out std_logic
    );
end entity;

architecture rtl of @NAME@ is
    signal tx_cnt   : integer range 0 to CLK_DIV - 1 := 0;
    signal tx_bit   : integer range 0 to 9 := 0;
    signal tx_shift : std_logic_vector(8 downto 0) := (others => '1');
    signal tx_act   : std_logic := '0';

    type rx_state_t is (RXS_IDLE, RXS_START, RXS_DATA, RXS_STOP, RXS_WAIT);
    signal rx_state : rx_state_t := RXS_IDLE;
    signal rx_sync  : std_logic_vector(1 downto 0) := "11";
    signal rx_cnt   : integer range 0 to CLK_DIV - 1 := 0;
    signal rx_bit   : integer range 0 to 7 := 0;
    signal rx_shift : std_logic_vector(7 downto 0) := (others => '0');
begin
    tx_busy <= tx_act;

    -- Transmitter: start bit, 8 data bits LSB first, stop bit.
    tx_proc : process(clk)
    begin
        if rising_edge(clk) then
            if rst = '1' then
                tx       <= '1';
                tx_act   <= '0';
                tx_cnt   <= 0;
                tx_bit   <= 0;
                tx_shift <= (others => '1');
            elsif tx_act = '0' then
                if tx_start = '1' then
                    tx       <= '0';
                    tx_act   <= '1';
                    tx_shift <= '1' & tx_data;
                    tx_cnt   <= 0;
                    tx_bit   <= 0;
                end if;
            elsif tx_cnt = CLK_DIV - 1 then
                tx_cnt <= 0;
                if tx_bit = 9 then
                    tx_act <= '0';
                    tx     <= '1';
                else
                    tx       <= tx_shift(0);
                    tx_shift <= '1' & tx_shift(8 downto 1);
                    tx_bit   <= tx_bit + 1;
                end if;
            else
                tx_cnt <= tx_cnt + 1;
            end if;
        end if;
    end process;

    -- Receiver: two-flop synchronizer, mid-bit sampling, start and stop bit checks.
    rx_proc : process(clk)
        variable rx_s : std_logic;
    begin
        if rising_edge(clk) then
            rx_s     := rx_sync(1);
            rx_valid <= '0';
            rx_error <= '0';
            if rst = '1' then
                rx_sync  <= "11";
                rx_state <= RXS_IDLE;
                rx_cnt   <= 0;
                rx_bit   <= 0;
                rx_shift <= (others => '0');
                rx_data  <= (others => '0');
            else
                rx_sync <= rx_sync(0) & rx;
                case rx_state is
                    when RXS_IDLE =>
                        if rx_s = '0' then
                            rx_cnt   <= CLK_DIV / 2;
                            rx_state <= RXS_START;
                        end if;
                    when RXS_START =>
                        if rx_cnt = 0 then
                            if rx_s = '0' then
                                rx_cnt   <= CLK_DIV - 1;
                                rx_bit   <= 0;
                                rx_state <= RXS_DATA;
                            else
                                rx_state <= RXS_IDLE;  -- glitch, not a start bit
                            end if;
                        else
                            rx_cnt <= rx_cnt - 1;
                        end if;
                    when RXS_DATA =>
                        if rx_cnt = 0 then
                            rx_shift <= rx_s & rx_shift(7 downto 1);
                            rx_cnt   <= CLK_DIV - 1;
                            if rx_bit = 7 then
                                rx_state <= RXS_STOP;
                            else
                                rx_bit <= rx_bit + 1;
                            end if;
                        else
                            rx_cnt <= rx_cnt - 1;
                        end if;
                    when RXS_STOP =>
                        if rx_cnt = 0 then
                            if rx_s = '1' then
                                rx_data  <= rx_shift;
                                rx_valid <= '1';
                                rx_state <= RXS_IDLE;
                            else
                                rx_error <= '1';
                                rx_state <= RXS_WAIT;
                            end if;
                        else
                            rx_cnt <= rx_cnt - 1;
                        end if;
                    when RXS_WAIT =>
                        if rx_s = '1' then  -- wait for the line to return to idle
                            rx_state <= RXS_IDLE;
                        end if;
                end case;
            end if;
        end if;
    end process;
end architecture;
"#;

const SPI_V: &str = r#"// @NAME@: SPI master, mode @MODE@ (CPOL = @CPOL@, CPHA = @CPHA@), @W@-bit words, MSB first.
// Generated by LogicRook Studio. SCLK = clk / (2 * HALF_DIV) = @SCLK@.
// Pulse start for one clock while busy is low. done pulses when rx_data holds the
// received word. cs_n stays low for the whole transfer.
module @NAME@ #(
    parameter integer DATA_W   = @W@,
    parameter integer HALF_DIV = @HALF@,
    parameter         CPOL     = 1'b@CPOL@,
    parameter         CPHA     = 1'b@CPHA@
) (
    input  wire              clk,
    input  wire              rst,      // synchronous, active high
    input  wire              start,
    input  wire [DATA_W-1:0] tx_data,
    output reg  [DATA_W-1:0] rx_data,
    output reg               busy,
    output reg               done,
    output reg               sclk,
    output reg               cs_n,
    output wire              mosi,
    input  wire              miso
);
    localparam integer DW = (HALF_DIV > 1) ? $clog2(HALF_DIV) : 1;
    localparam integer EW = $clog2(2 * DATA_W + 1);

    reg [DW-1:0]     div_cnt;
    reg [EW-1:0]     edges;      // SCLK edges still to generate
    reg [DATA_W-1:0] sh_tx;
    reg [DATA_W-1:0] sh_rx;

    assign mosi = sh_tx[DATA_W-1];
    wire leading = ~edges[0];    // edges counts down from an even number

    always @(posedge clk) begin
        if (rst) begin
            busy    <= 1'b0;
            done    <= 1'b0;
            sclk    <= CPOL;
            cs_n    <= 1'b1;
            div_cnt <= {DW{1'b0}};
            edges   <= {EW{1'b0}};
            sh_tx   <= {DATA_W{1'b0}};
            sh_rx   <= {DATA_W{1'b0}};
            rx_data <= {DATA_W{1'b0}};
        end else begin
            done <= 1'b0;
            if (!busy) begin
                sclk <= CPOL;
                if (start) begin
                    busy    <= 1'b1;
                    cs_n    <= 1'b0;
                    sh_tx   <= tx_data;
                    div_cnt <= {DW{1'b0}};
                    edges   <= 2 * DATA_W;
                end
            end else if (div_cnt == HALF_DIV - 1) begin
                div_cnt <= {DW{1'b0}};
                if (edges == 0) begin
                    busy    <= 1'b0;
                    cs_n    <= 1'b1;
                    done    <= 1'b1;
                    rx_data <= sh_rx;
                end else begin
                    sclk  <= ~sclk;
                    edges <= edges - 1'b1;
                    if (leading ^ CPHA)
                        sh_rx <= {sh_rx[DATA_W-2:0], miso};       // sampling edge
                    else if (!(CPHA && edges == 2 * DATA_W))
                        sh_tx <= {sh_tx[DATA_W-2:0], 1'b0};       // shifting edge
                end
            end else begin
                div_cnt <= div_cnt + 1'b1;
            end
        end
    end
endmodule
"#;

const SPI_VHDL: &str = r#"-- @NAME@: SPI master, mode @MODE@ (CPOL = @CPOL@, CPHA = @CPHA@), @W@-bit words, MSB first.
-- Generated by LogicRook Studio. SCLK = clk / (2 * HALF_DIV) = @SCLK@.
-- Pulse start for one clock while busy is low. done pulses when rx_data holds the
-- received word. cs_n stays low for the whole transfer.
library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    generic (
        DATA_W   : positive  := @W@;
        HALF_DIV : positive  := @HALF@;
        CPOL     : std_logic := '@CPOL@';
        CPHA     : std_logic := '@CPHA@'
    );
    port (
        clk     : in  std_logic;
        rst     : in  std_logic;  -- synchronous, active high
        start   : in  std_logic;
        tx_data : in  std_logic_vector(DATA_W-1 downto 0);
        rx_data : out std_logic_vector(DATA_W-1 downto 0);
        busy    : out std_logic;
        done    : out std_logic;
        sclk    : out std_logic;
        cs_n    : out std_logic;
        mosi    : out std_logic;
        miso    : in  std_logic
    );
end entity;

architecture rtl of @NAME@ is
    signal div_cnt : integer range 0 to HALF_DIV - 1 := 0;
    signal edges   : integer range 0 to 2 * DATA_W := 0;  -- SCLK edges still to generate
    signal sh_tx   : std_logic_vector(DATA_W-1 downto 0) := (others => '0');
    signal sh_rx   : std_logic_vector(DATA_W-1 downto 0) := (others => '0');
    signal busy_r  : std_logic := '0';
    signal sclk_r  : std_logic := CPOL;
begin
    mosi <= sh_tx(DATA_W-1);
    busy <= busy_r;
    sclk <= sclk_r;

    process(clk)
        variable leading : boolean;
    begin
        if rising_edge(clk) then
            done <= '0';
            if rst = '1' then
                busy_r  <= '0';
                sclk_r  <= CPOL;
                cs_n    <= '1';
                div_cnt <= 0;
                edges   <= 0;
                sh_tx   <= (others => '0');
                sh_rx   <= (others => '0');
                rx_data <= (others => '0');
            elsif busy_r = '0' then
                sclk_r <= CPOL;
                if start = '1' then
                    busy_r  <= '1';
                    cs_n    <= '0';
                    sh_tx   <= tx_data;
                    div_cnt <= 0;
                    edges   <= 2 * DATA_W;
                end if;
            elsif div_cnt = HALF_DIV - 1 then
                div_cnt <= 0;
                if edges = 0 then
                    busy_r  <= '0';
                    cs_n    <= '1';
                    done    <= '1';
                    rx_data <= sh_rx;
                else
                    leading := (edges mod 2) = 0;
                    sclk_r  <= not sclk_r;
                    edges   <= edges - 1;
                    if leading = (CPHA = '0') then
                        sh_rx <= sh_rx(DATA_W-2 downto 0) & miso;  -- sampling edge
                    elsif not (CPHA = '1' and edges = 2 * DATA_W) then
                        sh_tx <= sh_tx(DATA_W-2 downto 0) & '0';   -- shifting edge
                    end if;
                end if;
            else
                div_cnt <= div_cnt + 1;
            end if;
        end if;
    end process;
end architecture;
"#;

const I2C_V: &str = r#"// @NAME@: I2C master, single-byte write or read, @SCL@ SCL from a @CLK@ MHz clock.
// Generated by LogicRook Studio.
// Drive the pins open-drain:  assign scl = scl_oe ? 1'b0 : 1'bz;
//                             assign sda = sda_oe ? 1'b0 : 1'bz;   and connect sda_in to sda.
// Pulse start while busy is low. rw = 0 writes wdata to addr, rw = 1 reads one byte into
// rdata. done pulses when the STOP condition has been sent; ack_err is set when the target
// did not acknowledge. Clock stretching is not supported.
module @NAME@ #(
    parameter integer QUARTER = @Q@   // clocks per quarter SCL period
) (
    input  wire       clk,
    input  wire       rst,       // synchronous, active high
    input  wire       start,
    input  wire       rw,
    input  wire [6:0] addr,
    input  wire [7:0] wdata,
    output reg  [7:0] rdata,
    output wire       busy,
    output reg        done,
    output reg        ack_err,
    output reg        scl_oe,
    output reg        sda_oe,
    input  wire       sda_in
);
    localparam integer QW = (QUARTER > 1) ? $clog2(QUARTER) : 1;
    localparam [1:0] S_IDLE = 2'd0, S_START = 2'd1, S_BIT = 2'd2, S_STOP = 2'd3;

    reg [1:0]    st;
    reg [QW-1:0] qcnt;
    reg [1:0]    ph;          // quarter of the SCL period that is ending
    reg [3:0]    bidx;        // 0-7 data bits, 8 = acknowledge
    reg [8:0]    sh;
    reg          data_phase;
    reg          rw_r;
    reg [7:0]    wdata_r;
    reg [7:0]    rx;

    assign busy = (st != S_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            st         <= S_IDLE;
            qcnt       <= {QW{1'b0}};
            ph         <= 2'd0;
            bidx       <= 4'd0;
            sh         <= 9'h1FF;
            data_phase <= 1'b0;
            rw_r       <= 1'b0;
            wdata_r    <= 8'd0;
            rx         <= 8'd0;
            rdata      <= 8'd0;
            done       <= 1'b0;
            ack_err    <= 1'b0;
            scl_oe     <= 1'b0;
            sda_oe     <= 1'b0;
        end else begin
            done <= 1'b0;
            if (st == S_IDLE) begin
                scl_oe <= 1'b0;
                sda_oe <= 1'b0;
                if (start) begin
                    st         <= S_START;
                    ack_err    <= 1'b0;
                    qcnt       <= {QW{1'b0}};
                    ph         <= 2'd0;
                    sh         <= {addr, rw, 1'b1};
                    rw_r       <= rw;
                    wdata_r    <= wdata;
                    data_phase <= 1'b0;
                end
            end else if (qcnt != QUARTER - 1) begin
                qcnt <= qcnt + 1'b1;
            end else begin
                qcnt <= {QW{1'b0}};
                ph   <= ph + 2'd1;
                case (st)
                    S_START: begin
                        if (ph == 2'd0)
                            sda_oe <= 1'b1;                 // SDA falls while SCL is high
                        else if (ph == 2'd2)
                            scl_oe <= 1'b1;
                        else if (ph == 2'd3) begin
                            st     <= S_BIT;
                            bidx   <= 4'd0;
                            sda_oe <= ~sh[8];
                        end
                    end
                    S_BIT: begin
                        if (ph == 2'd0) begin
                            scl_oe <= 1'b0;                 // SCL rises
                        end else if (ph == 2'd2) begin
                            scl_oe <= 1'b1;                 // sample, then SCL falls
                            if (bidx == 4'd8) begin
                                if (!(data_phase && rw_r) && sda_in)
                                    ack_err <= 1'b1;
                            end else if (data_phase && rw_r) begin
                                rx <= {rx[6:0], sda_in};
                            end
                        end else if (ph == 2'd3) begin
                            if (bidx == 4'd8) begin
                                if (!data_phase && !ack_err) begin
                                    data_phase <= 1'b1;
                                    bidx       <= 4'd0;
                                    sh         <= rw_r ? 9'h1FF : {wdata_r, 1'b1};
                                    sda_oe     <= rw_r ? 1'b0 : ~wdata_r[7];
                                end else begin
                                    st     <= S_STOP;
                                    sda_oe <= 1'b1;
                                end
                            end else begin
                                bidx   <= bidx + 4'd1;
                                sh     <= {sh[7:0], 1'b1};
                                sda_oe <= ~sh[7];
                            end
                        end
                    end
                    S_STOP: begin
                        if (ph == 2'd0)
                            scl_oe <= 1'b0;                 // SCL rises
                        else if (ph == 2'd1)
                            sda_oe <= 1'b0;                 // SDA rises: STOP
                        else if (ph == 2'd3) begin
                            st    <= S_IDLE;
                            done  <= 1'b1;
                            rdata <= rx;
                        end
                    end
                    default: st <= S_IDLE;
                endcase
            end
        end
    end
endmodule
"#;

const I2C_VHDL: &str = r#"-- @NAME@: I2C master, single-byte write or read, @SCL@ SCL from a @CLK@ MHz clock.
-- Generated by LogicRook Studio.
-- Drive the pins open-drain:  scl <= '0' when scl_oe = '1' else 'Z';
--                             sda <= '0' when sda_oe = '1' else 'Z';   and connect sda_in to sda.
-- Pulse start while busy is low. rw = '0' writes wdata to addr, rw = '1' reads one byte into
-- rdata. done pulses when the STOP condition has been sent; ack_err is set when the target
-- did not acknowledge. Clock stretching is not supported.
library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    generic (
        QUARTER : positive := @Q@  -- clocks per quarter SCL period
    );
    port (
        clk     : in  std_logic;
        rst     : in  std_logic;  -- synchronous, active high
        start   : in  std_logic;
        rw      : in  std_logic;
        addr    : in  std_logic_vector(6 downto 0);
        wdata   : in  std_logic_vector(7 downto 0);
        rdata   : out std_logic_vector(7 downto 0);
        busy    : out std_logic;
        done    : out std_logic;
        ack_err : out std_logic;
        scl_oe  : out std_logic;
        sda_oe  : out std_logic;
        sda_in  : in  std_logic
    );
end entity;

architecture rtl of @NAME@ is
    type state_t is (S_IDLE, S_START, S_BIT, S_STOP);
    signal st         : state_t := S_IDLE;
    signal qcnt       : integer range 0 to QUARTER - 1 := 0;
    signal ph         : integer range 0 to 3 := 0;  -- quarter of the SCL period that is ending
    signal bidx       : integer range 0 to 8 := 0;  -- 0-7 data bits, 8 = acknowledge
    signal sh         : std_logic_vector(8 downto 0) := (others => '1');
    signal data_phase : std_logic := '0';
    signal rw_r       : std_logic := '0';
    signal wdata_r    : std_logic_vector(7 downto 0) := (others => '0');
    signal rx         : std_logic_vector(7 downto 0) := (others => '0');
    signal nack       : std_logic := '0';
begin
    busy    <= '0' when st = S_IDLE else '1';
    ack_err <= nack;

    process(clk)
        variable nsh : std_logic_vector(8 downto 0);
    begin
        if rising_edge(clk) then
            done <= '0';
            if rst = '1' then
                st         <= S_IDLE;
                qcnt       <= 0;
                ph         <= 0;
                bidx       <= 0;
                sh         <= (others => '1');
                data_phase <= '0';
                rw_r       <= '0';
                wdata_r    <= (others => '0');
                rx         <= (others => '0');
                rdata      <= (others => '0');
                nack       <= '0';
                scl_oe     <= '0';
                sda_oe     <= '0';
            elsif st = S_IDLE then
                scl_oe <= '0';
                sda_oe <= '0';
                if start = '1' then
                    st         <= S_START;
                    nack       <= '0';
                    qcnt       <= 0;
                    ph         <= 0;
                    sh         <= addr & rw & '1';
                    rw_r       <= rw;
                    wdata_r    <= wdata;
                    data_phase <= '0';
                end if;
            elsif qcnt /= QUARTER - 1 then
                qcnt <= qcnt + 1;
            else
                qcnt <= 0;
                ph   <= (ph + 1) mod 4;
                case st is
                    when S_START =>
                        if ph = 0 then
                            sda_oe <= '1';  -- SDA falls while SCL is high
                        elsif ph = 2 then
                            scl_oe <= '1';
                        elsif ph = 3 then
                            st     <= S_BIT;
                            bidx   <= 0;
                            sda_oe <= not sh(8);
                        end if;
                    when S_BIT =>
                        if ph = 0 then
                            scl_oe <= '0';  -- SCL rises
                        elsif ph = 2 then
                            scl_oe <= '1';  -- sample, then SCL falls
                            if bidx = 8 then
                                if not (data_phase = '1' and rw_r = '1') and sda_in = '1' then
                                    nack <= '1';
                                end if;
                            elsif data_phase = '1' and rw_r = '1' then
                                rx <= rx(6 downto 0) & sda_in;
                            end if;
                        elsif ph = 3 then
                            if bidx = 8 then
                                if data_phase = '0' and nack = '0' then
                                    if rw_r = '1' then
                                        nsh := (others => '1');
                                    else
                                        nsh := wdata_r & '1';
                                    end if;
                                    sh         <= nsh;
                                    data_phase <= '1';
                                    bidx       <= 0;
                                    sda_oe     <= not nsh(8);
                                else
                                    st     <= S_STOP;
                                    sda_oe <= '1';
                                end if;
                            else
                                bidx   <= bidx + 1;
                                sh     <= sh(7 downto 0) & '1';
                                sda_oe <= not sh(7);
                            end if;
                        end if;
                    when S_STOP =>
                        if ph = 0 then
                            scl_oe <= '0';  -- SCL rises
                        elsif ph = 1 then
                            sda_oe <= '0';  -- SDA rises: STOP
                        elsif ph = 3 then
                            st    <= S_IDLE;
                            done  <= '1';
                            rdata <= rx;
                        end if;
                    when others =>
                        st <= S_IDLE;
                end case;
            end if;
        end if;
    end process;
end architecture;
"#;

const DEBOUNCE_V: &str = r#"// @NAME@: switch debouncer, @MS@ ms at @CLK@ MHz.
// Generated by LogicRook Studio.
// btn_in is synchronized, and btn_clean only changes after the input has been stable for
// DEBOUNCE_TICKS clocks. btn_rise / btn_fall pulse for one clock on each accepted change.
// For an active-low button, invert btn_in.
module @NAME@ #(
    parameter integer DEBOUNCE_TICKS = @TICKS@
) (
    input  wire clk,
    input  wire rst,          // synchronous, active high
    input  wire btn_in,
    output reg  btn_clean,
    output reg  btn_rise,
    output reg  btn_fall
);
    localparam integer CW = $clog2(DEBOUNCE_TICKS + 1);

    reg [1:0]    sync;
    reg [CW-1:0] cnt;

    always @(posedge clk) begin
        if (rst) begin
            sync      <= 2'b00;
            cnt       <= {CW{1'b0}};
            btn_clean <= 1'b0;
            btn_rise  <= 1'b0;
            btn_fall  <= 1'b0;
        end else begin
            sync     <= {sync[0], btn_in};
            btn_rise <= 1'b0;
            btn_fall <= 1'b0;
            if (sync[1] == btn_clean) begin
                cnt <= {CW{1'b0}};
            end else if (cnt == DEBOUNCE_TICKS - 1) begin
                cnt       <= {CW{1'b0}};
                btn_clean <= sync[1];
                btn_rise  <= sync[1];
                btn_fall  <= ~sync[1];
            end else begin
                cnt <= cnt + 1'b1;
            end
        end
    end
endmodule
"#;

const DEBOUNCE_VHDL: &str = r#"-- @NAME@: switch debouncer, @MS@ ms at @CLK@ MHz.
-- Generated by LogicRook Studio.
-- btn_in is synchronized, and btn_clean only changes after the input has been stable for
-- DEBOUNCE_TICKS clocks. btn_rise / btn_fall pulse for one clock on each accepted change.
-- For an active-low button, invert btn_in.
library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    generic (
        DEBOUNCE_TICKS : positive := @TICKS@
    );
    port (
        clk       : in  std_logic;
        rst       : in  std_logic;  -- synchronous, active high
        btn_in    : in  std_logic;
        btn_clean : out std_logic;
        btn_rise  : out std_logic;
        btn_fall  : out std_logic
    );
end entity;

architecture rtl of @NAME@ is
    signal sync  : std_logic_vector(1 downto 0) := "00";
    signal cnt   : integer range 0 to DEBOUNCE_TICKS - 1 := 0;
    signal state : std_logic := '0';
begin
    btn_clean <= state;

    process(clk)
    begin
        if rising_edge(clk) then
            btn_rise <= '0';
            btn_fall <= '0';
            if rst = '1' then
                sync  <= "00";
                cnt   <= 0;
                state <= '0';
            else
                sync <= sync(0) & btn_in;
                if sync(1) = state then
                    cnt <= 0;
                elsif cnt = DEBOUNCE_TICKS - 1 then
                    cnt      <= 0;
                    state    <= sync(1);
                    btn_rise <= sync(1);
                    btn_fall <= not sync(1);
                else
                    cnt <= cnt + 1;
                end if;
            end if;
        end if;
    end process;
end architecture;
"#;

const PWM_V: &str = r#"// @NAME@: @CH@-channel PWM, @W@-bit resolution, @FREQ@ at @CLK@ MHz.
// Generated by LogicRook Studio.
// Channel i's duty cycle is duty[i*RES_W +: RES_W]: 0 = always low, @W@'h@MAX@ = always high.
module @NAME@ #(
    parameter integer RES_W    = @W@,
    parameter integer CHANNELS = @CH@
) (
    input  wire                      clk,
    input  wire                      rst,   // synchronous, active high
    input  wire [CHANNELS*RES_W-1:0] duty,
    output reg  [CHANNELS-1:0]       pwm
);
    // The counter runs 0 .. 2^RES_W - 2, so a duty of all ones is a 100 % duty cycle.
    localparam [RES_W-1:0] TOP = {RES_W{1'b1}} - 1'b1;

    reg [RES_W-1:0] ctr;
    integer i;

    always @(posedge clk) begin
        if (rst) begin
            ctr <= {RES_W{1'b0}};
            pwm <= {CHANNELS{1'b0}};
        end else begin
            ctr <= (ctr == TOP) ? {RES_W{1'b0}} : ctr + 1'b1;
            for (i = 0; i < CHANNELS; i = i + 1)
                pwm[i] <= (ctr < duty[i*RES_W +: RES_W]);
        end
    end
endmodule
"#;

const PWM_VHDL: &str = r#"-- @NAME@: @CH@-channel PWM, @W@-bit resolution, @FREQ@ at @CLK@ MHz.
-- Generated by LogicRook Studio.
-- Channel i's duty cycle is duty((i+1)*RES_W-1 downto i*RES_W): 0 = always low,
-- all ones (x"@MAX@") = always high.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity @NAME@ is
    generic (
        RES_W    : positive := @W@;
        CHANNELS : positive := @CH@
    );
    port (
        clk  : in  std_logic;
        rst  : in  std_logic;  -- synchronous, active high
        duty : in  std_logic_vector(CHANNELS*RES_W-1 downto 0);
        pwm  : out std_logic_vector(CHANNELS-1 downto 0)
    );
end entity;

architecture rtl of @NAME@ is
    -- The counter runs 0 .. 2^RES_W - 2, so a duty of all ones is a 100 % duty cycle.
    constant TOP : unsigned(RES_W-1 downto 0) := to_unsigned(2**RES_W - 2, RES_W);
    signal ctr   : unsigned(RES_W-1 downto 0) := (others => '0');
begin
    process(clk)
    begin
        if rising_edge(clk) then
            if rst = '1' then
                ctr <= (others => '0');
                pwm <= (others => '0');
            else
                if ctr = TOP then
                    ctr <= (others => '0');
                else
                    ctr <= ctr + 1;
                end if;
                for i in 0 to CHANNELS-1 loop
                    if ctr < unsigned(duty((i+1)*RES_W-1 downto i*RES_W)) then
                        pwm(i) <= '1';
                    else
                        pwm(i) <= '0';
                    end if;
                end loop;
            end if;
        end if;
    end process;
end architecture;
"#;

const RESET_V: &str = r#"// @NAME@: reset synchronizer, @ST@ stages.
// Generated by LogicRook Studio.
// srst_out asserts as soon as arst_in asserts and releases @ST@ clocks after arst_in is
// released, synchronously to clk. Both are active high.
module @NAME@ #(
    parameter integer STAGES = @ST@
) (
    input  wire clk,
    input  wire arst_in,
    output wire srst_out
);
    reg [STAGES-1:0] pipe;

    always @(posedge clk or posedge arst_in) begin
        if (arst_in)
            pipe <= {STAGES{1'b1}};
        else
            pipe <= {pipe[STAGES-2:0], 1'b0};
    end

    assign srst_out = pipe[STAGES-1];
endmodule
"#;

const RESET_VHDL: &str = r#"-- @NAME@: reset synchronizer, @ST@ stages.
-- Generated by LogicRook Studio.
-- srst_out asserts as soon as arst_in asserts and releases @ST@ clocks after arst_in is
-- released, synchronously to clk. Both are active high.
library ieee;
use ieee.std_logic_1164.all;

entity @NAME@ is
    generic (
        STAGES : positive := @ST@
    );
    port (
        clk      : in  std_logic;
        arst_in  : in  std_logic;
        srst_out : out std_logic
    );
end entity;

architecture rtl of @NAME@ is
    signal pipe : std_logic_vector(STAGES-1 downto 0) := (others => '1');
begin
    process(clk, arst_in)
    begin
        if arst_in = '1' then
            pipe <= (others => '1');
        elsif rising_edge(clk) then
            pipe <= pipe(STAGES-2 downto 0) & '0';
        end if;
    end process;

    srst_out <= pipe(STAGES-1);
end architecture;
"#;

// =============================================================================================
// Constraints
// =============================================================================================

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum ConsFormat {
    #[default]
    Pcf,
    Lpf,
    Pdc,
    Sdc,
}

impl ConsFormat {
    pub fn ext(self) -> &'static str {
        match self {
            ConsFormat::Pcf => "pcf",
            ConsFormat::Lpf => "lpf",
            ConsFormat::Pdc => "pdc",
            ConsFormat::Sdc => "sdc",
        }
    }

    pub fn from_ext(ext: &str) -> Option<Self> {
        match ext.to_ascii_lowercase().as_str() {
            "pcf" => Some(ConsFormat::Pcf),
            "lpf" => Some(ConsFormat::Lpf),
            "pdc" => Some(ConsFormat::Pdc),
            "sdc" => Some(ConsFormat::Sdc),
            _ => None,
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            ConsFormat::Pcf => "PCF",
            ConsFormat::Lpf => "LPF",
            ConsFormat::Pdc => "PDC",
            ConsFormat::Sdc => "SDC",
        }
    }

    fn has_pins(self) -> bool {
        self != ConsFormat::Sdc
    }

    fn has_iostd(self) -> bool {
        matches!(self, ConsFormat::Lpf | ConsFormat::Pdc)
    }

    fn has_drive_slew(self) -> bool {
        matches!(self, ConsFormat::Lpf | ConsFormat::Pdc)
    }

    fn has_exceptions(self) -> bool {
        self == ConsFormat::Sdc
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum Pull {
    #[default]
    Default,
    None,
    Up,
    Down,
}

impl Pull {
    fn label(self) -> &'static str {
        match self {
            Pull::Default => "Default",
            Pull::None => "None",
            Pull::Up => "Pull-up",
            Pull::Down => "Pull-down",
        }
    }
    fn keyword(self) -> &'static str {
        match self {
            Pull::Default => "",
            Pull::None => "NONE",
            Pull::Up => "UP",
            Pull::Down => "DOWN",
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum Slew {
    #[default]
    Default,
    Slow,
    Fast,
}

impl Slew {
    fn label(self) -> &'static str {
        match self {
            Slew::Default => "Default",
            Slew::Slow => "Slow",
            Slew::Fast => "Fast",
        }
    }
    fn keyword(self) -> &'static str {
        match self {
            Slew::Default => "",
            Slew::Slow => "SLOW",
            Slew::Fast => "FAST",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct ClockRow {
    pub port: String,
    pub mhz: f64,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct PinRow {
    pub port: String,
    pub pin: String,
    /// Empty = device default.
    pub iostd: String,
    pub pull: Pull,
    /// 0 = device default.
    pub drive_ma: u8,
    pub slew: Slew,
}

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum ExceptionKind {
    #[default]
    FalsePath,
    MaxDelay,
    AsyncClocks,
}

impl ExceptionKind {
    fn label(self) -> &'static str {
        match self {
            ExceptionKind::FalsePath => "False path",
            ExceptionKind::MaxDelay => "Max delay",
            ExceptionKind::AsyncClocks => "Async clocks",
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Default, Debug)]
pub enum Scope {
    #[default]
    Ports,
    Clocks,
    Cells,
}

impl Scope {
    fn label(self) -> &'static str {
        match self {
            Scope::Ports => "Ports",
            Scope::Clocks => "Clocks",
            Scope::Cells => "Cells",
        }
    }
    fn getter(self) -> &'static str {
        match self {
            Scope::Ports => "get_ports",
            Scope::Clocks => "get_clocks",
            Scope::Cells => "get_cells",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct ExceptionRow {
    pub kind: ExceptionKind,
    pub scope: Scope,
    pub from: String,
    pub to: String,
    pub ns: f64,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct ConstraintSet {
    pub clocks: Vec<ClockRow>,
    pub pins: Vec<PinRow>,
    pub exceptions: Vec<ExceptionRow>,
}

impl ConstraintSet {
    pub fn is_empty(&self) -> bool {
        self.clocks.is_empty() && self.pins.is_empty() && self.exceptions.is_empty()
    }
}

/// Text of a constraints file plus everything the format couldn't express.
#[derive(Clone, Debug, PartialEq, Default)]
pub struct ConstraintsOutput {
    pub text: String,
    /// Settings that were left out or rows that were skipped.
    pub warnings: Vec<String>,
    /// Number of statements written.
    pub statements: usize,
}

fn valid_port(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '[' | ']' | '.' | '$'))
}

fn valid_pin(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
}

fn iostd_options(f: Family) -> &'static [&'static str] {
    match f {
        Family::Ice40 => &[],
        Family::Ecp5 => &["LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVDS", "SSTL135_I", "HSUL12"],
        Family::MachXo2 => &["LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVTTL33", "LVDS25"],
        Family::Nexus => &["LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVCMOS10", "LVDS"],
    }
}

fn plural(n: usize, one: &str, many: &str) -> String {
    if n == 1 {
        format!("1 {one}")
    } else {
        format!("{n} {many}")
    }
}

/// Writes `set` in `fmt`. Rows that can't be written and settings the format can't express
/// are reported in `warnings` instead of being dropped silently.
pub fn emit_constraints(fmt: ConsFormat, set: &ConstraintSet, header: &str) -> ConstraintsOutput {
    let mut out = ConstraintsOutput::default();
    let mut t = String::new();
    if !header.is_empty() {
        t.push_str(&format!("# {header}\n"));
    }

    // ---- pins
    if fmt.has_pins() {
        let mut seen: Vec<&str> = Vec::new();
        let (mut lost_iostd, mut lost_drive, mut lost_slew, mut lost_pull) = (0, 0, 0, 0);
        for (i, r) in set.pins.iter().enumerate() {
            let port = r.port.trim();
            let pin = r.pin.trim();
            if port.is_empty() && pin.is_empty() {
                continue;
            }
            if !valid_port(port) {
                out.warnings.push(format!("Pin row {}: \"{}\" isn't a valid port name, row skipped.", i + 1, port));
                continue;
            }
            if !valid_pin(pin) {
                out.warnings.push(format!("Pin row {} ({port}): enter a package pin, row skipped.", i + 1));
                continue;
            }
            if seen.contains(&port) {
                out.warnings.push(format!("{port} is assigned more than once; only the first row is written."));
                continue;
            }
            seen.push(port);
            match fmt {
                ConsFormat::Pcf => {
                    let mut flags = String::new();
                    match r.pull {
                        Pull::Up => flags.push_str("-pullup yes "),
                        Pull::None => flags.push_str("-pullup no "),
                        Pull::Down => lost_pull += 1,
                        Pull::Default => {}
                    }
                    if !r.iostd.is_empty() {
                        lost_iostd += 1;
                    }
                    if r.drive_ma != 0 {
                        lost_drive += 1;
                    }
                    if r.slew != Slew::Default {
                        lost_slew += 1;
                    }
                    t.push_str(&format!("set_io {flags}{port} {pin}\n"));
                    out.statements += 1;
                }
                ConsFormat::Lpf => {
                    t.push_str(&format!("LOCATE COMP \"{port}\" SITE \"{pin}\";\n"));
                    out.statements += 1;
                    let attrs = lpf_attrs(r);
                    if !attrs.is_empty() {
                        t.push_str(&format!("IOBUF PORT \"{port}\" {attrs};\n"));
                        out.statements += 1;
                    }
                }
                ConsFormat::Pdc => {
                    t.push_str(&format!("ldc_set_location -site {{{pin}}} [get_ports {{{port}}}]\n"));
                    out.statements += 1;
                    let attrs = lpf_attrs(r);
                    if !attrs.is_empty() {
                        t.push_str(&format!("ldc_set_port -iobuf {{{attrs}}} [get_ports {{{port}}}]\n"));
                        out.statements += 1;
                    }
                }
                ConsFormat::Sdc => {}
            }
        }
        if lost_iostd > 0 {
            out.warnings.push(format!("PCF can't set I/O standards ({} set); the bank voltage decides.", plural(lost_iostd, "pin", "pins")));
        }
        if lost_drive > 0 {
            out.warnings.push(format!("PCF can't set drive strength; left out for {}.", plural(lost_drive, "pin", "pins")));
        }
        if lost_slew > 0 {
            out.warnings.push(format!("PCF can't set slew rate; left out for {}.", plural(lost_slew, "pin", "pins")));
        }
        if lost_pull > 0 {
            out.warnings.push(format!("iCE40 has no pull-downs; left out for {}.", plural(lost_pull, "pin", "pins")));
        }
    } else {
        let n = set.pins.iter().filter(|r| !r.port.trim().is_empty()).count();
        if n > 0 {
            out.warnings.push(format!("SDC carries timing only; {} not written.", plural(n, "pin assignment is", "pin assignments are")));
        }
    }

    // ---- clocks
    let mut seen: Vec<&str> = Vec::new();
    for (i, c) in set.clocks.iter().enumerate() {
        let port = c.port.trim();
        if port.is_empty() {
            continue;
        }
        if !valid_port(port) {
            out.warnings.push(format!("Clock row {}: \"{port}\" isn't a valid port name, row skipped.", i + 1));
            continue;
        }
        if !(c.mhz > 0.0) {
            out.warnings.push(format!("Clock {port}: enter a frequency, row skipped."));
            continue;
        }
        if seen.contains(&port) {
            out.warnings.push(format!("Clock {port} is listed more than once; only the first row is written."));
            continue;
        }
        seen.push(port);
        let mhz = num(c.mhz, 4);
        let period = format!("{:.3}", 1000.0 / c.mhz);
        match fmt {
            ConsFormat::Pcf => t.push_str(&format!("set_frequency {port} {mhz}\n")),
            ConsFormat::Lpf => t.push_str(&format!("FREQUENCY PORT \"{port}\" {mhz} MHZ;\n")),
            ConsFormat::Pdc | ConsFormat::Sdc => {
                t.push_str(&format!("create_clock -name {{{port}}} -period {period} [get_ports {{{port}}}]\n"))
            }
        }
        out.statements += 1;
    }

    // ---- exceptions
    let ex: Vec<&ExceptionRow> = set.exceptions.iter().filter(|e| !e.from.trim().is_empty() || !e.to.trim().is_empty()).collect();
    if fmt.has_exceptions() {
        for (i, e) in ex.iter().enumerate() {
            let from = e.from.trim();
            let to = e.to.trim();
            let bad = |s: &str| !s.is_empty() && !s.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '[' | ']' | '.' | '*' | '/' | '$'));
            if bad(from) || bad(to) {
                out.warnings.push(format!("Exception row {}: names may only use letters, digits, _ [ ] . / * $; row skipped.", i + 1));
                continue;
            }
            let g = e.scope.getter();
            let ends = {
                let mut s = String::new();
                if !from.is_empty() {
                    s.push_str(&format!(" -from [{g} {{{from}}}]"));
                }
                if !to.is_empty() {
                    s.push_str(&format!(" -to [{g} {{{to}}}]"));
                }
                s
            };
            match e.kind {
                ExceptionKind::FalsePath => t.push_str(&format!("set_false_path{ends}\n")),
                ExceptionKind::MaxDelay => {
                    if !(e.ns > 0.0) {
                        out.warnings.push(format!("Exception row {}: enter a delay, row skipped.", i + 1));
                        continue;
                    }
                    t.push_str(&format!("set_max_delay {}{ends}\n", num(e.ns, 3)))
                }
                ExceptionKind::AsyncClocks => {
                    if from.is_empty() || to.is_empty() {
                        out.warnings.push(format!("Exception row {}: async clock groups need two clocks, row skipped.", i + 1));
                        continue;
                    }
                    t.push_str(&format!(
                        "set_clock_groups -asynchronous -group [get_clocks {{{from}}}] -group [get_clocks {{{to}}}]\n"
                    ))
                }
            }
            out.statements += 1;
        }
    } else if !ex.is_empty() {
        out.warnings.push(format!(
            "{} can't express timing exceptions; {} not written. Switch to SDC to export them.",
            fmt.label(),
            plural(ex.len(), "exception is", "exceptions are")
        ));
    }

    out.text = t;
    out
}

fn lpf_attrs(r: &PinRow) -> String {
    let mut a: Vec<String> = Vec::new();
    if !r.iostd.is_empty() {
        a.push(format!("IO_TYPE={}", r.iostd));
    }
    if r.pull != Pull::Default {
        a.push(format!("PULLMODE={}", r.pull.keyword()));
    }
    if r.drive_ma != 0 {
        a.push(format!("DRIVE={}", r.drive_ma));
    }
    if r.slew != Slew::Default {
        a.push(format!("SLEWRATE={}", r.slew.keyword()));
    }
    a.join(" ")
}

/// Reads constraints written in `fmt` (best effort; unknown statements are ignored).
pub fn parse_constraints(fmt: ConsFormat, text: &str) -> ConstraintSet {
    let mut set = ConstraintSet::default();
    let pin_mut = |set: &mut ConstraintSet, port: &str| -> usize {
        if let Some(i) = set.pins.iter().position(|p| p.port == port) {
            i
        } else {
            set.pins.push(PinRow { port: port.to_string(), ..Default::default() });
            set.pins.len() - 1
        }
    };
    let apply_attrs = |row: &mut PinRow, attrs: &str| {
        for kv in attrs.split_whitespace() {
            if let Some((k, v)) = kv.split_once('=') {
                let v = v.trim_matches('"');
                match k.to_ascii_uppercase().as_str() {
                    "IO_TYPE" => row.iostd = v.to_ascii_uppercase(),
                    "PULLMODE" => {
                        row.pull = match v.to_ascii_uppercase().as_str() {
                            "UP" => Pull::Up,
                            "DOWN" => Pull::Down,
                            "NONE" => Pull::None,
                            _ => Pull::Default,
                        }
                    }
                    "DRIVE" => row.drive_ma = v.parse().unwrap_or(0),
                    "SLEWRATE" => {
                        row.slew = match v.to_ascii_uppercase().as_str() {
                            "SLOW" => Slew::Slow,
                            "FAST" => Slew::Fast,
                            _ => Slew::Default,
                        }
                    }
                    _ => {}
                }
            }
        }
    };
    let braced_after = |line: &str, flag: &str| -> Option<String> {
        let pos = line.find(flag)?;
        let rest = line[pos + flag.len()..].trim_start();
        if let Some(r) = rest.strip_prefix('{') {
            Some(r[..r.find('}')?].trim().to_string())
        } else {
            rest.split_whitespace().next().map(|w| w.trim_matches('"').to_string())
        }
    };
    let getter_arg = |s: &str| -> Option<(Scope, String)> {
        for (g, sc) in [("get_ports", Scope::Ports), ("get_clocks", Scope::Clocks), ("get_cells", Scope::Cells), ("get_nets", Scope::Cells)] {
            if let Some(p) = s.find(g) {
                let rest = s[p + g.len()..].trim_start();
                let name = if let Some(r) = rest.strip_prefix('{') {
                    r[..r.find('}')?].trim().to_string()
                } else {
                    rest.split(|c: char| c == ']' || c.is_whitespace()).next()?.trim_matches('"').to_string()
                };
                return Some((sc, name));
            }
        }
        None
    };

    match fmt {
        ConsFormat::Pcf => {
            for raw in text.lines() {
                let line = raw.split('#').next().unwrap_or("").trim();
                let toks: Vec<&str> = line.split_whitespace().collect();
                match toks.first().copied() {
                    Some("set_io") => {
                        let mut pull = Pull::Default;
                        let mut pos: Vec<&str> = Vec::new();
                        let mut i = 1;
                        while i < toks.len() {
                            match toks[i] {
                                "-pullup" => {
                                    pull = if toks.get(i + 1).map(|s| s.eq_ignore_ascii_case("yes")).unwrap_or(false) { Pull::Up } else { Pull::None };
                                    i += 2;
                                }
                                "-pullup_resistor" => i += 2,
                                t if t.starts_with('-') => i += 1,
                                t => {
                                    pos.push(t);
                                    i += 1;
                                }
                            }
                        }
                        if pos.len() >= 2 {
                            let idx = pin_mut(&mut set, pos[0]);
                            set.pins[idx].pin = pos[1].to_string();
                            set.pins[idx].pull = pull;
                        }
                    }
                    Some("set_frequency") if toks.len() >= 3 => {
                        if let Ok(m) = toks[2].parse::<f64>() {
                            set.clocks.push(ClockRow { port: toks[1].to_string(), mhz: m });
                        }
                    }
                    _ => {}
                }
            }
        }
        ConsFormat::Lpf => {
            let clean: String = text
                .lines()
                .map(|l| l.split('#').next().unwrap_or("").split("//").next().unwrap_or(""))
                .collect::<Vec<_>>()
                .join(" ");
            for stmt in clean.split(';') {
                let s = stmt.trim();
                let up = s.to_ascii_uppercase();
                let quoted: Vec<String> = s.split('"').skip(1).step_by(2).map(|x| x.to_string()).collect();
                if up.starts_with("LOCATE COMP") && quoted.len() >= 2 {
                    let idx = pin_mut(&mut set, &quoted[0]);
                    set.pins[idx].pin = quoted[1].clone();
                } else if up.starts_with("IOBUF PORT") && !quoted.is_empty() {
                    let idx = pin_mut(&mut set, &quoted[0]);
                    let after = s.splitn(3, '"').nth(2).unwrap_or("");
                    apply_attrs(&mut set.pins[idx], after);
                } else if up.starts_with("FREQUENCY PORT") || up.starts_with("FREQUENCY NET") {
                    if let Some(p) = quoted.first() {
                        let after = s.splitn(3, '"').nth(2).unwrap_or("");
                        if let Some(m) = after.split_whitespace().find_map(|w| w.parse::<f64>().ok()) {
                            set.clocks.push(ClockRow { port: p.clone(), mhz: m });
                        }
                    }
                }
            }
        }
        ConsFormat::Pdc | ConsFormat::Sdc => {
            for raw in text.lines() {
                let line = raw.trim();
                if line.starts_with('#') || line.is_empty() {
                    continue;
                }
                let cmd = line.split_whitespace().next().unwrap_or("");
                match cmd {
                    "ldc_set_location" => {
                        if let (Some(site), Some((_, port))) = (braced_after(line, "-site"), getter_arg(line)) {
                            let idx = pin_mut(&mut set, &port);
                            set.pins[idx].pin = site;
                        }
                    }
                    "ldc_set_port" => {
                        if let (Some(attrs), Some((_, port))) = (braced_after(line, "-iobuf"), getter_arg(line)) {
                            let idx = pin_mut(&mut set, &port);
                            apply_attrs(&mut set.pins[idx], &attrs);
                        }
                    }
                    "create_clock" => {
                        let period = braced_after(line, "-period").and_then(|p| p.parse::<f64>().ok());
                        if let (Some(p), Some((_, port))) = (period, getter_arg(line)) {
                            if p > 0.0 {
                                set.clocks.push(ClockRow { port, mhz: 1000.0 / p });
                            }
                        }
                    }
                    "set_false_path" | "set_max_delay" => {
                        let from = line.find("-from").and_then(|p| getter_arg(&line[p..]));
                        let to = line.find("-to").and_then(|p| getter_arg(&line[p..]));
                        let scope = from.as_ref().or(to.as_ref()).map(|x| x.0).unwrap_or_default();
                        let ns = if cmd == "set_max_delay" {
                            line.split_whitespace().nth(1).and_then(|v| v.parse().ok()).unwrap_or(0.0)
                        } else {
                            0.0
                        };
                        set.exceptions.push(ExceptionRow {
                            kind: if cmd == "set_max_delay" { ExceptionKind::MaxDelay } else { ExceptionKind::FalsePath },
                            scope,
                            from: from.map(|x| x.1).unwrap_or_default(),
                            to: to.map(|x| x.1).unwrap_or_default(),
                            ns,
                        });
                    }
                    "set_clock_groups" => {
                        let groups: Vec<String> = line.split("-group").skip(1).filter_map(|g| getter_arg(g).map(|x| x.1)).collect();
                        if groups.len() >= 2 {
                            set.exceptions.push(ExceptionRow {
                                kind: ExceptionKind::AsyncClocks,
                                scope: Scope::Clocks,
                                from: groups[0].clone(),
                                to: groups[1].clone(),
                                ns: 0.0,
                            });
                        }
                    }
                    _ => {}
                }
            }
        }
    }
    set
}

/// Expands top-level ports into constraint rows (one per bit for buses, preserving declared indices).
fn port_bits(ports: &[WizardPort]) -> Vec<String> {
    let mut v = Vec::new();
    for p in ports {
        v.extend(p.bit_names());
    }
    v
}

// =============================================================================================
// Memory initialisation files
// =============================================================================================

#[derive(Clone, Debug, PartialEq)]
pub struct MemoryImage {
    pub width: usize,
    pub words: Vec<u32>,
}

impl MemoryImage {
    pub fn mask(&self) -> u32 {
        if self.width >= 32 {
            u32::MAX
        } else {
            (1u32 << self.width) - 1
        }
    }

    pub fn hex_digits(&self) -> usize {
        self.width.div_ceil(4).max(1)
    }

    /// `$readmemh` text: one word per line, zero-padded to the word width.
    pub fn to_readmemh(&self) -> String {
        let d = self.hex_digits();
        let mut s = String::with_capacity(self.words.len() * (d + 1));
        for w in &self.words {
            s.push_str(&format!("{:0d$X}\n", w & self.mask()));
        }
        s
    }
}

/// Parses `$readmemh` text. Honors `@address` records and `//` / `/* */` comments.
/// Returns the words and the largest number of hex digits seen in one word.
pub fn parse_readmemh(text: &str, max_words: usize) -> Result<(Vec<u32>, usize), String> {
    let mut words: Vec<u32> = Vec::new();
    let mut addr = 0usize;
    let mut digits = 1usize;
    let mut in_block = false;
    for (ln, raw) in text.lines().enumerate() {
        let mut line = String::new();
        let mut rest = raw;
        loop {
            if in_block {
                match rest.find("*/") {
                    Some(p) => {
                        rest = &rest[p + 2..];
                        in_block = false;
                    }
                    None => break,
                }
            } else {
                match (rest.find("/*"), rest.find("//")) {
                    (Some(b), Some(c)) if c < b => {
                        line.push_str(&rest[..c]);
                        break;
                    }
                    (Some(b), _) => {
                        line.push_str(&rest[..b]);
                        line.push(' ');
                        rest = &rest[b + 2..];
                        in_block = true;
                    }
                    (None, Some(c)) => {
                        line.push_str(&rest[..c]);
                        break;
                    }
                    (None, None) => {
                        line.push_str(rest);
                        break;
                    }
                }
            }
        }
        for tok in line.split_whitespace() {
            if let Some(a) = tok.strip_prefix('@') {
                addr = usize::from_str_radix(a, 16).map_err(|_| format!("Line {}: bad address \"{tok}\".", ln + 1))?;
                continue;
            }
            let t = tok.replace('_', "");
            let t = t.trim_start_matches("0x").trim_start_matches("0X");
            let clean: String = t.chars().map(|c| if matches!(c, 'x' | 'X' | 'z' | 'Z') { '0' } else { c }).collect();
            let v = u32::from_str_radix(&clean, 16).map_err(|_| format!("Line {}: \"{tok}\" isn't a hex word (32 bits max).", ln + 1))?;
            if addr >= max_words {
                return Err(format!("The file has more than {max_words} words."));
            }
            if words.len() <= addr {
                words.resize(addr + 1, 0);
            }
            words[addr] = v;
            digits = digits.max(clean.len());
            addr += 1;
        }
    }
    if words.is_empty() {
        return Err("The file contains no data.".into());
    }
    Ok((words, digits))
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum MemFill {
    Zeros,
    Ramp,
    Random,
    Sine,
}

fn fill_words(words: &mut [u32], mask: u32, how: MemFill, seed: u64) {
    let n = words.len().max(1);
    let mut x = seed | 1;
    for (i, w) in words.iter_mut().enumerate() {
        *w = match how {
            MemFill::Zeros => 0,
            MemFill::Ramp => (i as u32) & mask,
            MemFill::Random => {
                x ^= x << 13;
                x ^= x >> 7;
                x ^= x << 17;
                (x as u32) & mask
            }
            MemFill::Sine => {
                let a = mask as f64 / 2.0;
                let v = a + a * (2.0 * std::f64::consts::PI * i as f64 / n as f64).sin();
                (v.round() as u64).min(mask as u64) as u32
            }
        };
    }
}

const MAX_MEM_WORDS: usize = 65536;

// =============================================================================================
// Hub state
// =============================================================================================

struct ExistingConstraints {
    name: String,
    set: Option<ConstraintSet>,
    read_at: Instant,
}

pub struct WizardsHub {
    pub tab: WizardTab,
    ctx: WizardContext,

    // Clocking
    pub pll: PllConfig,
    pll_touched: bool,
    pll_cache: Option<((Family, u64, u64), PllSolution)>,

    // IP cores
    pub ip: IpConfig,
    ip_search: String,
    ip_index: usize,
    diagram: crate::graph_ui::Editor,
    pipeline_id: Option<&'static str>,
    ip_category: String,

    // Constraints
    pub cons_format: ConsFormat,
    pub cons: ConstraintSet,
    /// Set when the table was loaded from the project's constraints file: output replaces it.
    cons_loaded_from: Option<String>,
    cons_message: Option<(Status, String)>,
    existing: Option<ExistingConstraints>,

    // Memory
    pub mem_name: String,
    pub mem: MemoryImage,
    mem_selected: usize,
    mem_edit: String,
    /// Address `mem_edit` was filled from.
    mem_edit_for: Option<usize>,
    mem_message: Option<(Status, String)>,

    // Per-frame FS caches (invalidated on project_dir / fs_rev change or 2s TTL)
    file_exists_cache: std::collections::HashMap<String, (bool, Instant)>,
    fs_checks: usize,
}

impl Default for WizardsHub {
    fn default() -> Self {
        Self {
            tab: WizardTab::Library,
            ip_search: String::new(),
            ip_index: 0,
            pipeline_id: None,
            diagram: Default::default(),
            ip_category: String::new(),
            ctx: WizardContext::default(),
            pll: PllConfig::default(),
            pll_touched: false,
            pll_cache: None,
            ip: IpConfig::default(),
            cons_format: ConsFormat::Pcf,
            cons: ConstraintSet::default(),
            cons_loaded_from: None,
            cons_message: None,
            existing: None,
            mem_name: "rom_init.hex".into(),
            mem: MemoryImage { width: 8, words: vec![0; 256] },
            mem_selected: 0,
            mem_edit: String::new(),
            mem_edit_for: None,
            mem_message: None,
            file_exists_cache: std::collections::HashMap::new(),
            fs_checks: 0,
        }
    }
}

fn portable_only(flow: &str) -> bool {
    crate::core::is_series7(flow) || flow.eq_ignore_ascii_case("gowin")
}

/// Wizard tabs available for `flow`. Portable flows (Series 7 and Gowin) hide Lattice-specific
/// Clocking and Constraints wizards while keeping the portable `$readmemh` Memory tab visible.
pub fn visible_tabs(flow: &str) -> &'static [(WizardTab, &'static str)] {
    const ALL_TABS: [(WizardTab, &str); 6] = [
        (WizardTab::Library, "Library"),
        (WizardTab::IpCores, "IP cores"),
        (WizardTab::Diagram, "Diagram"),
        (WizardTab::Clocking, "Clocking"),
        (WizardTab::Constraints, "Constraints"),
        (WizardTab::Memory, "Memory"),
    ];
    const PORTABLE_TABS: [(WizardTab, &str); 4] = [
        (WizardTab::Library, "Library"),
        (WizardTab::IpCores, "IP cores"),
        (WizardTab::Diagram, "Diagram"),
        (WizardTab::Memory, "Memory"),
    ];
    if portable_only(flow) {
        &PORTABLE_TABS
    } else {
        &ALL_TABS
    }
}

impl WizardsHub {
    /// Number of filesystem checks (`is_file` / `read_to_string`) performed by this hub.
    pub fn fs_check_count(&self) -> usize {
        self.fs_checks
    }

    /// Updates the project context. Cheap; call every frame before [`WizardsHub::ui`].
    pub fn set_context(&mut self, ctx: WizardContext) {
        if ctx == self.ctx {
            return;
        }
        let flow_changed = ctx.flow != self.ctx.flow;
        let dir_or_fs_changed =
            ctx.project_dir != self.ctx.project_dir || ctx.fs_rev != self.ctx.fs_rev;
        let target_changed =
            ctx.constraints_file != self.ctx.constraints_file || ctx.project_dir != self.ctx.project_dir;
        self.ctx = ctx;
        if flow_changed {
            let fam = Family::from_flow(&self.ctx.flow);
            self.pll.family = fam;
            if !self.pll_touched {
                let (fi, fo) = pll_default_freqs(fam);
                self.pll.fin_mhz = fi;
                self.pll.fout_mhz = fo;
            }
            if fam != Family::Ice40 {
                self.pll.use_pad = false;
            }
            if self.cons_format != ConsFormat::Sdc {
                self.cons_format = fam.native_format();
            }
        }
        if dir_or_fs_changed {
            self.file_exists_cache.clear();
            self.existing = None;
        }
        if target_changed {
            self.existing = None;
            self.cons_loaded_from = None;
        }
    }

    fn family(&self) -> Family {
        Family::from_flow(&self.ctx.flow)
    }

    /// Draws the wizards. Returns the files the user asked to add this frame.
    pub fn ui(&mut self, ui: &mut Ui) -> Vec<GeneratedFile> {
        let mut out = Vec::new();
        ui.spacing_mut().item_spacing.y = 0.0;
        egui::Frame::none()
            .fill(pal().panel)
            .inner_margin(Margin { left: 16.0, right: 16.0, top: 6.0, bottom: 0.0 })
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                let tabs = visible_tabs(&self.ctx.flow);
                if !tabs.iter().any(|(tab,_)| *tab == self.tab) {
                    self.tab = WizardTab::Library;
                }
                theme::tabs(ui, &mut self.tab, tabs);
            });
        theme::hline(ui);
        egui::Frame::none().inner_margin(Margin::same(16.0)).show(ui, |ui| {
            ui.spacing_mut().item_spacing.y = 6.0;
            ui.set_width(ui.available_width());
            ui.set_height(ui.available_height());
            match self.tab {
                WizardTab::Library => self.ui_library(ui, &mut out),
                WizardTab::Diagram => self.diagram.ui(ui, self.ctx.project_dir.is_some(), &mut out),
                WizardTab::Clocking => self.ui_pll(ui, &mut out),
                WizardTab::IpCores => self.ui_ip(ui, &mut out),
                WizardTab::Constraints => self.ui_constraints(ui, &mut out),
                WizardTab::Memory => self.ui_memory(ui, &mut out),
            }
        });
        if !out.is_empty() {
            self.file_exists_cache.clear();
        }
        out
    }

    fn project_dir(&self) -> Option<&Path> {
        self.ctx.project_dir.as_deref()
    }

    fn file_exists_cached(&mut self, name: &str) -> bool {
        let Some(dir) = self.ctx.project_dir.as_deref() else {
            return false;
        };
        if let Some(&(exists, checked_at)) = self.file_exists_cache.get(name) {
            if checked_at.elapsed() < Duration::from_secs(2) {
                return exists;
            }
        }
        self.fs_checks += 1;
        let exists = dir.join(name).is_file();
        self.file_exists_cache.insert(name.to_string(), (exists, Instant::now()));
        exists
    }

    /// Primary button that adds a new file, with a note below it if the file exists. Returns true when clicked.
    fn add_file_button(&mut self, ui: &mut Ui, file_name: Option<&str>, blocker: Option<&str>) -> bool {
        let clicked = self.add_button(ui, "Add to project", file_name, blocker);
        self.replace_note(ui, file_name);
        clicked
    }

    fn replace_note(&mut self, ui: &mut Ui, file_name: Option<&str>) {
        if let Some(name) = file_name {
            if self.file_exists_cached(name) {
                hint(ui, &format!("{name} already exists. You'll be asked before it's replaced."));
            }
        }
    }

    /// Primary button for the project. Returns true when clicked.
    fn add_button(&self, ui: &mut Ui, text: &str, file_name: Option<&str>, blocker: Option<&str>) -> bool {
        let has_project = self.ctx.project_dir.is_some();
        let enabled = has_project && file_name.is_some() && blocker.is_none();
        let resp = ui.add_enabled_ui(enabled, |ui| theme::primary_button(ui, icon::FILE_PLUS, text)).inner;
        let resp = if !has_project {
            resp.on_disabled_hover_text("Open a project first")
        } else if let Some(b) = blocker {
            resp.on_disabled_hover_text(b)
        } else {
            resp
        };
        resp.clicked() && enabled
    }

    // =========================================================================================
    // Clocking
    // =========================================================================================

    fn pll_solution(&mut self) -> PllSolution {
        let key = (self.pll.family, self.pll.fin_mhz.to_bits(), self.pll.fout_mhz.to_bits());
        if let Some((k, s)) = &self.pll_cache {
            if *k == key {
                return s.clone();
            }
        }
        let s = solve_pll(self.pll.family, self.pll.fin_mhz, self.pll.fout_mhz);
        self.pll_cache = Some((key, s.clone()));
        s
    }

    fn ui_pll(&mut self, ui: &mut Ui, out: &mut Vec<GeneratedFile>) {
        let sol = self.pll_solution();
        let code = generate_pll(&self.pll, &sol);
        let fam = self.pll.family;
        let file_name = sanitize_file_name(&format!("{}.{}", self.pll.name, self.pll.hdl.ext()), &[self.pll.hdl.ext()]);
        let p = pal();
        let (mut left, mut right) = two_panes(ui, 400.0);

        scroll_form(&mut left, "pll_form", |ui| {
            theme::card().show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(theme::title("PLL"));
                ui.label(theme::muted("Turn a reference clock into the frequency your design needs."));
                ui.add_space(10.0);

                field(ui, "Family", |ui| {
                    let mut f = self.pll.family;
                    if theme::segmented(
                        ui,
                        &mut f,
                        &[(Family::Ice40, "iCE40"), (Family::Ecp5, "ECP5"), (Family::MachXo2, "MachXO2/3"), (Family::Nexus, "Nexus")],
                    ) {
                        self.pll.family = f;
                        if f != Family::Ice40 {
                            self.pll.use_pad = false;
                        }
                    }
                    let proj = self.family();
                    if !self.ctx.flow.is_empty() && proj != self.pll.family {
                        if theme::ghost_button(ui, icon::ARROW_CLOCKWISE, &format!("Use project family ({})", proj.label())).clicked() {
                            self.pll.family = proj;
                        }
                    }
                });

                field(ui, "Module name", |ui| {
                    ui.add(egui::TextEdit::singleline(&mut self.pll.name).desired_width(220.0).font(egui::TextStyle::Monospace));
                    if let Err(e) = validate_ident(&self.pll.name) {
                        message(ui, Status::Fail, &e);
                    }
                });

                if fam != Family::Nexus {
                    let lim = pll_limits(fam);
                    field(ui, "Input clock", |ui| {
                        if mhz_input(ui, &mut self.pll.fin_mhz, 1.0..=500.0) {
                            self.pll_touched = true;
                        }
                        if let Some(l) = lim {
                            hint(ui, &format!("{}–{} MHz", num(l.fin.0, 4), num(l.fin.1, 4)));
                        }
                    });
                    field(ui, "Output clock", |ui| {
                        if mhz_input(ui, &mut self.pll.fout_mhz, 1.0..=500.0) {
                            self.pll_touched = true;
                        }
                        if let Some(l) = lim {
                            hint(ui, &format!("{}–{} MHz", num(l.fout.0, 4), num(l.fout.1, 4)));
                        }
                    });
                    field(ui, "Presets", |ui| {
                        ui.horizontal_wrapped(|ui| {
                            for (fi, fo) in pll_presets(fam) {
                                if theme::button(ui, "", &format!("{} → {} MHz", num(*fi, 3), num(*fo, 3))).clicked() {
                                    self.pll.fin_mhz = *fi;
                                    self.pll.fout_mhz = *fo;
                                    self.pll_touched = true;
                                }
                            }
                        });
                    });
                    field(ui, "Language", |ui| {
                        theme::segmented(ui, &mut self.pll.hdl, &[(Hdl::Verilog, "Verilog"), (Hdl::Vhdl, "VHDL")]);
                    });
                    if fam == Family::Ice40 {
                        field(ui, "Reference input", |ui| {
                            theme::segmented(ui, &mut self.pll.use_pad, &[(false, "Fabric clock"), (true, "PLL input pin")]);
                            hint(
                                ui,
                                if self.pll.use_pad {
                                    "SB_PLL40_PAD: clk_in must come from the package pin that feeds the PLL."
                                } else {
                                    "SB_PLL40_CORE: clk_in can be any clock in the fabric."
                                },
                            );
                        });
                    }
                    ui.checkbox(&mut self.pll.reset_port, "Reset input (active high)");
                }
            });

        });

        theme::card().show(&mut right, |ui| {
            ui.set_width(ui.available_width());
            if fam == Family::Nexus {
                message(ui, Status::Info, NEXUS_PLL_MSG);
                return;
            }
            ui.horizontal(|ui| {
                ui.label(theme::title("Result"));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if sol.is_valid() {
                        theme::status_chip(ui, Status::Pass, "Within limits");
                    } else {
                        theme::status_chip(ui, Status::Fail, "Not achievable");
                    }
                });
            });
            ui.add_space(8.0);
            if sol.is_valid() {
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = 28.0;
                    theme::metric(ui, "Output", &num(sol.achieved_mhz, 4), "MHz", "", p.text);
                    let ppm = sol.error_ppm();
                    let col = if ppm.abs() > 1000.0 { p.warning } else { p.text };
                    theme::metric(ui, "Error", &format!("{:+.0}", ppm), "ppm", "", col);
                });
                ui.add_space(8.0);
                theme::inset().show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    egui::Grid::new("pll_params").num_columns(2).spacing(Vec2::new(16.0, 4.0)).show(ui, |ui| {
                        let lim = pll_limits(fam).unwrap_or(PllLimits { fin: (0.0, 0.0), pfd: (0.0, 0.0), vco: (0.0, 0.0), fout: (0.0, 0.0) });
                        theme::kv_row(ui, "VCO", theme::mono(format!("{} MHz", num(sol.vco_mhz, 3))));
                        theme::kv_row(ui, "", theme::small(format!("range {}–{} MHz", num(lim.vco.0, 3), num(lim.vco.1, 3))));
                        theme::kv_row(ui, "Phase detector", theme::mono(format!("{} MHz", num(sol.pfd_mhz, 4))));
                        match sol.params {
                            Some(PllParams::Ice40 { divr, divf, divq, filter_range }) => {
                                theme::kv_row(ui, "Primitive", theme::mono(if self.pll.use_pad { "SB_PLL40_PAD" } else { "SB_PLL40_CORE" }));
                                theme::kv_row(ui, "DIVR", theme::mono(divr.to_string()));
                                theme::kv_row(ui, "DIVF", theme::mono(divf.to_string()));
                                theme::kv_row(ui, "DIVQ", theme::mono(divq.to_string()));
                                theme::kv_row(ui, "FILTER_RANGE", theme::mono(filter_range.to_string()));
                            }
                            Some(PllParams::Ehx { clki_div, clkfb_div, clkop_div }) => {
                                theme::kv_row(ui, "Primitive", theme::mono(if fam == Family::Ecp5 { "EHXPLLL" } else { "EHXPLLJ" }));
                                theme::kv_row(ui, "CLKI_DIV", theme::mono(clki_div.to_string()));
                                theme::kv_row(ui, "CLKFB_DIV", theme::mono(clkfb_div.to_string()));
                                theme::kv_row(ui, "CLKOP_DIV", theme::mono(clkop_div.to_string()));
                            }
                            None => {}
                        }
                    });
                });
            }
            for e in &sol.errors {
                message(ui, Status::Fail, e);
            }
            for w in &sol.warnings {
                message(ui, Status::Warn, w);
            }
            if fam == Family::Ice40 && self.ctx.device.contains("384") {
                message(ui, Status::Warn, "The iCE40 LP384 has no PLL.");
            }
            ui.add_space(10.0);
            let blocker = code.as_ref().err().map(|s| s.as_str());
            if self.add_file_button(ui, file_name.as_deref(), blocker) {
                if let (Ok(c), Some(n)) = (&code, &file_name) {
                    out.push(GeneratedFile { name: n.clone(), content: c.clone(), append: false });
                }
            }
        });
        right.add_space(12.0);

        match &code {
            Ok(c) => preview_card(&mut right, "pll_preview", "Preview", file_name.as_deref().unwrap_or(""), c),
            Err(e) => theme::card().show(&mut right, |ui| {
                ui.set_width(ui.available_width());
                ui.set_min_height(240.0);
                theme::empty_state(
                    ui,
                    icon::WAVE_SINE,
                    if fam == Family::Nexus { "Not available for Nexus" } else { "Nothing to preview" },
                    if fam == Family::Nexus { "Use Radiant's PLL module for this family." } else { e.as_str() },
                    None,
                );
            }).response,
        };
    }

    // =========================================================================================
    // IP cores
    // =========================================================================================

    fn ui_library(&mut self, ui: &mut Ui, out: &mut Vec<GeneratedFile>) {
        use crate::ip::CATALOG;
        let (mut left, mut right) = two_panes(ui, 336.0);
        left.label(theme::title("IP library"));
        left.add(egui::TextEdit::singleline(&mut self.ip_search)
            .hint_text("Search by name or function").desired_width(f32::INFINITY));
        left.horizontal_wrapped(|ui| {
            egui::ComboBox::from_id_salt("ip_category")
                .selected_text(if self.ip_category.is_empty() { "All categories" } else { &self.ip_category })
                .show_ui(ui, |ui| {
                    ui.selectable_value(&mut self.ip_category, String::new(), "All categories");
                    let mut previous = "";
                    for entry in CATALOG.iter() {
                        if previous != entry.category {
                            ui.selectable_value(&mut self.ip_category, entry.category.into(), entry.category);
                            previous = entry.category;
                        }
                    }
                });
            if ui.small_button("Clear").clicked() {
                self.ip_search.clear();
                self.ip_category.clear();
            }
        });
        let hits: Vec<_> = CATALOG.iter().enumerate().filter(|(_,entry)| {
            (self.ip_category.is_empty() || self.ip_category == entry.category) && entry.matches(&self.ip_search)
        }).collect();
        left.label(theme::muted(format!("{} of {} modules", hits.len(), CATALOG.len())));
        let Some(&(first, _)) = hits.first() else {
            left.label("Try a shorter search or clear the category.");
            return;
        };
        if !hits.iter().any(|(i,_)| *i == self.ip_index) { self.ip_index = first; }
        scroll_form(&mut left, "ip_list", |ui| {
            let mut last = "";
            for (i,entry) in hits {
                if entry.category != last {
                    ui.add_space(6.0);
                    theme::section_label(ui, entry.category);
                    last=entry.category;
                }
                if ui.selectable_label(i == self.ip_index, entry.title).on_hover_text(entry.description).clicked() {
                    self.ip_index = i;
                }
            }
        });
        let entry = &CATALOG[self.ip_index];
        right.label(theme::title(entry.title));
        right.label(entry.description);
        let file = format!("{}.v", entry.id);
        let mut source = entry.code.as_str();
        if let Some((alternate, stages)) = entry.pipeline() {
            let mut piped = self.pipeline_id == Some(entry.id);
            right.horizontal_wrapped(|ui| {
                theme::segmented(ui, &mut piped, &[(false, "Default"), (true, "Extra pipeline stage")]);
                let n = stages + usize::from(piped);
                ui.label(theme::muted(format!("Latency {n} cycles")));
            });
            if piped {
                self.pipeline_id = Some(entry.id);
                source = alternate;
                let note = match entry.id {
                    "population_count" => "Connect clk. The registered counter samples on the rising edge.",
                    "signed_product" => "Splits the multiply into two partial products. Can use more DSPs and lower Fmax.",
                    _ => "The first result arrives one cycle later. Delay any aligned valid signal too.",
                };
                right.label(theme::muted(note));
            } else if self.pipeline_id == Some(entry.id) {
                self.pipeline_id = None;
            }
        }
        right.horizontal_wrapped(|ui| {
            if let Some(kind) = entry.generator {
                if theme::button(ui, "", "Configure").clicked() {
                    if self.ip.kind != kind {
                        self.ip = IpConfig {kind, name: entry.id.into(), ..Default::default()};
                    }
                    self.tab = WizardTab::IpCores;
                }
                ui.label(theme::muted("Showing generator defaults"));
            }
            if self.add_file_button(ui, Some(&file), None) {
                out.push(GeneratedFile { name: file.clone(), content: source.into(), append: false });
            }
        });
        preview_card(&mut right, "ip_library_preview", "Verilog", &file, source);
    }

    fn ui_ip(&mut self, ui: &mut Ui, out: &mut Vec<GeneratedFile>) {
        let gen = generate_ip(&self.ip);
        let file_name = sanitize_file_name(&format!("{}.{}", self.ip.name, self.ip.hdl.ext()), &[self.ip.hdl.ext()]);
        let (mut left, mut right) = two_panes(ui, 400.0);

        scroll_form(&mut left, "ip_form", |ui| {
            theme::card().show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(theme::title("IP cores"));
                ui.label(theme::muted("Configure ISC-licensed HDL and check its ports before adding it."));
                ui.add_space(8.0);
                for k in IpKind::ALL {
                    if list_item(ui, self.ip.kind == k, k.label(), k.desc()) && self.ip.kind != k {
                        if self.ip.name == self.ip.kind.default_name() || validate_ident(&self.ip.name).is_err() {
                            self.ip.name = k.default_name().into();
                        }
                        self.ip.kind = k;
                    }
                }
            });
            ui.add_space(12.0);
            theme::card().show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(theme::title(self.ip.kind.label()));
                ui.add_space(8.0);
                field(ui, "Module name", |ui| {
                    ui.add(egui::TextEdit::singleline(&mut self.ip.name).desired_width(220.0).font(egui::TextStyle::Monospace));
                    if let Err(e) = validate_ident(&self.ip.name) {
                        message(ui, Status::Fail, &e);
                    }
                });
                field(ui, "Language", |ui| {
                    theme::segmented(ui, &mut self.ip.hdl, &[(Hdl::Verilog, "Verilog"), (Hdl::Vhdl, "VHDL")]);
                });
                let cfg = &mut self.ip;
                match cfg.kind {
                    IpKind::SyncFifo | IpKind::DualPortRam => {
                        field(ui, "Word width", |ui| {
                            unit_drag(ui, &mut cfg.data_width, 1..=72, "bits");
                        });
                        field(ui, "Depth", |ui| {
                            let max = if cfg.kind == IpKind::SyncFifo { 4096 } else { 16384 };
                            pow2_combo(ui, "ip_depth", &mut cfg.depth, 16, max, "words");
                            let bits = cfg.depth * cfg.data_width;
                            if portable_only(&self.ctx.flow) {
                                hint(ui, &format!("{bits} bits. Check memory mapping after synthesis."));
                            } else {
                                let fam = Family::from_flow(&self.ctx.flow);
                                hint(ui, &format!("{} bits, about {} \u{00d7} {}", bits, bits.div_ceil(fam.ebr_bits()), fam.ebr_name()));
                            }
                        });
                        if cfg.kind == IpKind::DualPortRam {
                            field(ui, "Initial contents (optional)", |ui| {
                                ui.add(
                                    egui::TextEdit::singleline(&mut cfg.init_file)
                                        .hint_text("none: starts at zero")
                                        .desired_width(220.0)
                                        .font(egui::TextStyle::Monospace),
                                );
                                if !cfg.init_file.trim().is_empty() {
                                    match sanitize_file_name(&cfg.init_file, &["hex", "mem"]) {
                                        Some(f) if f != cfg.init_file.trim() => hint(ui, &format!("Will use {f}")),
                                        Some(_) => hint(ui, "A $readmemh file in the project folder. Create one on the Memory tab."),
                                        None => message(ui, Status::Fail, "Enter a valid file name."),
                                    }
                                }
                            });
                        }
                    }
                    IpKind::Uart => {
                        field(ui, "Clock", |ui| {
                            mhz_input(ui, &mut cfg.clk_mhz, 1.0..=500.0);
                        });
                        field(ui, "Baud rate", |ui| {
                            egui::ComboBox::from_id_salt("ip_baud").selected_text(cfg.baud.to_string()).show_ui(ui, |ui| {
                                for b in [9600u32, 19_200, 38_400, 57_600, 115_200, 230_400, 460_800, 921_600, 1_000_000, 3_000_000] {
                                    ui.selectable_value(&mut cfg.baud, b, b.to_string());
                                }
                            });
                        });
                    }
                    IpKind::SpiMaster => {
                        field(ui, "Mode", |ui| {
                            theme::segmented(ui, &mut cfg.spi_mode, &[(0u8, "0"), (1, "1"), (2, "2"), (3, "3")]);
                            hint(ui, &format!("CPOL = {}, CPHA = {}", cfg.spi_mode >> 1, cfg.spi_mode & 1));
                        });
                        field(ui, "Word width", |ui| {
                            unit_drag(ui, &mut cfg.data_width, 4..=32, "bits");
                        });
                        field(ui, "Clock", |ui| {
                            mhz_input(ui, &mut cfg.clk_mhz, 1.0..=500.0);
                        });
                        field(ui, "SCLK", |ui| {
                            mhz_input(ui, &mut cfg.sclk_mhz, 0.001..=250.0);
                        });
                    }
                    IpKind::I2cMaster => {
                        field(ui, "Clock", |ui| {
                            mhz_input(ui, &mut cfg.clk_mhz, 1.0..=500.0);
                        });
                        field(ui, "SCL speed", |ui| {
                            theme::segmented(ui, &mut cfg.i2c_khz, &[(100u32, "100 kHz"), (400, "400 kHz"), (1000, "1 MHz")]);
                        });
                    }
                    IpKind::Debouncer => {
                        field(ui, "Clock", |ui| {
                            mhz_input(ui, &mut cfg.clk_mhz, 1.0..=500.0);
                        });
                        field(ui, "Debounce time", |ui| {
                            unit_drag(ui, &mut cfg.debounce_ms, 1..=1000, "ms");
                        });
                    }
                    IpKind::Pwm => {
                        field(ui, "Clock", |ui| {
                            mhz_input(ui, &mut cfg.clk_mhz, 1.0..=500.0);
                        });
                        field(ui, "Resolution", |ui| {
                            unit_drag(ui, &mut cfg.pwm_bits, 2..=16, "bits");
                        });
                        field(ui, "Channels", |ui| {
                            unit_drag(ui, &mut cfg.channels, 1..=32, "");
                        });
                    }
                    IpKind::ResetSync => {
                        field(ui, "Synchronizer stages", |ui| {
                            unit_drag(ui, &mut cfg.stages, 2..=8, "flip-flops");
                        });
                    }
                }
                match &gen {
                    Ok(g) => {
                        for (st, n) in &g.notes {
                            message(ui, *st, n);
                        }
                    }
                    Err(e) => {
                        if validate_ident(&self.ip.name).is_ok() {
                            message(ui, Status::Fail, e);
                        }
                    }
                }
                ui.add_space(10.0);
                let blocker = gen.as_ref().err().map(|s| s.as_str());
                if self.add_file_button(ui, file_name.as_deref(), blocker) {
                    if let (Ok(g), Some(n)) = (&gen, &file_name) {
                        out.push(GeneratedFile { name: n.clone(), content: g.code.clone(), append: false });
                    }
                }
            });
        });

        match &gen {
            Ok(g) => preview_card(&mut right, "ip_preview", "Preview", file_name.as_deref().unwrap_or(""), &g.code),
            Err(e) => theme::card().show(&mut right, |ui| {
                ui.set_width(ui.available_width());
                ui.set_min_height(240.0);
                theme::empty_state(ui, icon::PUZZLE_PIECE, "Nothing to preview", e, None);
            }).response,
        };
    }

    // =========================================================================================
    // Constraints
    // =========================================================================================

    fn cons_target(&self) -> (String, bool) {
        let ext = self.cons_format.ext();
        if let Some(f) = &self.ctx.constraints_file {
            if let Some(name) = sanitize_file_name(f, &[]) {
                if name.to_ascii_lowercase().ends_with(&format!(".{ext}")) {
                    return (name, true);
                }
            }
        }
        (format!("constraints.{ext}"), false)
    }

    fn refresh_existing(&mut self) {
        let (name, _) = self.cons_target();
        let stale = match &self.existing {
            Some(e) => e.name != name || e.read_at.elapsed() > Duration::from_secs(2),
            None => true,
        };
        if !stale {
            return;
        }
        let set = match self.ctx.project_dir.as_deref() {
            Some(dir) => {
                self.fs_checks += 1;
                std::fs::read_to_string(dir.join(&name))
                    .ok()
                    .map(|t| parse_constraints(self.cons_format, &t))
            }
            None => None,
        };
        self.existing = Some(ExistingConstraints { name, set, read_at: Instant::now() });
    }

    fn ui_constraints(&mut self, ui: &mut Ui, out: &mut Vec<GeneratedFile>) {
        self.refresh_existing();
        let fam = self.family();
        let fmt = self.cons_format;
        let (target, _) = self.cons_target();
        let replace = self.cons_loaded_from.as_deref() == Some(target.as_str());
        let existing_set = self
            .existing
            .as_ref()
            .filter(|e| e.name == target)
            .and_then(|e| e.set.clone());
        let header = if replace { "Constraints (LogicRook Studio constraints editor)" } else { "Added by the LogicRook Studio constraints editor" };
        let emitted = emit_constraints(fmt, &self.cons, header);

        // Conflicts with lines already in the file we append to.
        let mut conflicts: Vec<String> = Vec::new();
        if let (false, Some(ex)) = (replace, &existing_set) {
            for r in &self.cons.pins {
                let port = r.port.trim();
                if !port.is_empty() && ex.pins.iter().any(|e| e.port == port) {
                    conflicts.push(port.to_string());
                }
            }
            for c in &self.cons.clocks {
                let port = c.port.trim();
                if !port.is_empty() && ex.clocks.iter().any(|e| e.port == port) && !conflicts.iter().any(|x| x == port) {
                    conflicts.push(port.to_string());
                }
            }
        }
        let blocker: Option<String> = if emitted.statements == 0 {
            Some("Add at least one complete row first".into())
        } else if !conflicts.is_empty() {
            Some(format!("Already constrained in {target}: {}", conflicts.join(", ")))
        } else {
            None
        };

        let full_w = ui.available_width();
        let (mut left, right) = two_panes(ui, (full_w * 0.58).max(560.0));
        let ports = port_bits(&self.ctx.top_ports);
        let skipped_ports: Vec<String> = self
            .ctx
            .top_ports
            .iter()
            .filter_map(WizardPort::skip_reason)
            .collect();

        scroll_form(&mut left, "cons_form", |ui| {
            theme::card().show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(theme::title("Constraints"));
                ui.label(theme::muted("Pin locations, I/O settings and clock frequencies for place and route."));
                ui.add_space(10.0);
                ui.horizontal_wrapped(|ui| {
                    let native = fam.native_format();
                    let mut f = self.cons_format;
                    let native_label = format!("{} ({})", native.label(), fam.label());
                    if theme::segmented(ui, &mut f, &[(native, native_label.as_str()), (ConsFormat::Sdc, "SDC (timing)")]) {
                        self.cons_format = f;
                        self.existing = None;
                    }
                    if self.cons_format != native && self.cons_format != ConsFormat::Sdc {
                        self.cons_format = native;
                    }
                });
                ui.add_space(4.0);
                hint(
                    ui,
                    &if replace {
                        format!("Replaces {target}.")
                    } else if existing_set.is_some() {
                        format!("Adds to the end of {target}.")
                    } else {
                        format!("Creates {target}.")
                    },
                );
                if fmt == ConsFormat::Sdc {
                    hint(ui, "Place and route reads pins and clocks from the native file. SDC is for timing analysis in other tools.");
                }
                ui.add_space(6.0);
                ui.horizontal_wrapped(|ui| {
                    if existing_set.is_some() && !replace {
                        if theme::button(ui, icon::UPLOAD_SIMPLE, &format!("Edit {target}")).on_hover_text("Load the file into the tables; adding then replaces it").clicked() {
                            if let Some(ex) = &existing_set {
                                self.cons = ex.clone();
                                self.cons_loaded_from = Some(target.clone());
                                self.cons_message = Some((Status::Info, format!("Loaded {target}.")));
                            }
                        }
                    }
                    if !ports.is_empty() && fmt.has_pins() && theme::button(ui, icon::LIST_PLUS, "Add design ports").clicked() {
                        let mut added = 0;
                        for b in &ports {
                            if !self.cons.pins.iter().any(|r| &r.port == b) {
                                self.cons.pins.push(PinRow { port: b.clone(), ..Default::default() });
                                added += 1;
                            }
                        }
                        self.cons_message = Some((Status::Info, if added == 0 { "All design ports are already listed.".into() } else { format!("Added {} ports. Enter their pins.", added) }));
                    }
                    if !self.cons.is_empty() && theme::ghost_button(ui, icon::ERASER, "Clear").clicked() {
                        self.cons = ConstraintSet::default();
                        self.cons_loaded_from = None;
                        self.cons_message = None;
                    }
                });
                if !skipped_ports.is_empty() {
                    let plural = if skipped_ports.len() == 1 { "" } else { "s" };
                    message(
                        ui,
                        Status::Warn,
                        &format!(
                            "Skipped oversized/parameterized vector{plural}: {}.",
                            skipped_ports.join(", ")
                        ),
                    );
                }
                if let Some((st, m)) = &self.cons_message {
                    message(ui, *st, m);
                }
            });

            // ---- Clocks
            ui.add_space(12.0);
            let mut add_clock = false;
            theme::card_with_header(
                ui,
                "Clocks",
                |ui| {
                    add_clock = theme::ghost_button(ui, icon::PLUS, "Add clock").clicked();
                },
                |ui| {
                    if self.cons.clocks.is_empty() {
                        ui.label(theme::muted("No clocks. Add each clock input so timing is checked against its frequency."));
                        return;
                    }
                    let mut remove = None;
                    egui::Grid::new("cons_clocks").num_columns(4).spacing(Vec2::new(10.0, 6.0)).show(ui, |ui| {
                        for h in ["Port", "Frequency", "Period", ""] {
                            ui.label(theme::small(h));
                        }
                        ui.end_row();
                        for (i, c) in self.cons.clocks.iter_mut().enumerate() {
                            port_edit(ui, ("cclk", i), &mut c.port, &ports, 150.0);
                            ui.horizontal(|ui| {
                                ui.add(egui::DragValue::new(&mut c.mhz).range(0.0..=1000.0).speed(0.1).max_decimals(4));
                                ui.label(theme::muted("MHz"));
                            });
                            ui.label(if c.mhz > 0.0 { theme::mono(format!("{:.3} ns", 1000.0 / c.mhz)) } else { theme::faint("—") });
                            if theme::icon_button(ui, icon::TRASH, "Remove").clicked() {
                                remove = Some(i);
                            }
                            ui.end_row();
                        }
                    });
                    if let Some(i) = remove {
                        self.cons.clocks.remove(i);
                    }
                },
            );

            if add_clock {
                let guess = self
                    .ctx
                    .top_ports
                    .iter()
                    .find(|p| p.is_input && p.width() == Some(1) && p.name.to_ascii_lowercase().contains("clk") && !self.cons.clocks.iter().any(|c| c.port == p.name))
                    .map(|p| p.name.clone())
                    .unwrap_or_default();
                self.cons.clocks.push(ClockRow { port: guess, mhz: 0.0 });
            }

            // ---- Pins
            if fmt.has_pins() {
                ui.add_space(12.0);
                let mut add_pin = false;
                theme::card_with_header(
                    ui,
                    "Pins",
                    |ui| {
                        add_pin = theme::ghost_button(ui, icon::PLUS, "Add pin").clicked();
                    },
                    |ui| {
                        if self.cons.pins.is_empty() {
                            ui.label(theme::muted(if ports.is_empty() {
                                "No pins. Add a row for each top-level port and enter its package pin."
                            } else {
                                "No pins. Use Add design ports to list the top-level ports."
                            }));
                            return;
                        }
                        let iostds = iostd_options(fam);
                        let mut remove = None;
                        let mut cols = 4;
                        if fmt.has_iostd() {
                            cols += 1;
                        }
                        if fmt.has_drive_slew() {
                            cols += 2;
                        }
                        egui::ScrollArea::horizontal().id_salt("cons_pins_h").show(ui, |ui| {
                            egui::Grid::new("cons_pins").num_columns(cols).spacing(Vec2::new(8.0, 6.0)).show(ui, |ui| {
                                ui.label(theme::small("Port"));
                                ui.label(theme::small("Pin"));
                                if fmt.has_iostd() {
                                    ui.label(theme::small("I/O standard"));
                                }
                                ui.label(theme::small("Pull"));
                                if fmt.has_drive_slew() {
                                    ui.label(theme::small("Drive"));
                                    ui.label(theme::small("Slew"));
                                }
                                ui.label("");
                                ui.end_row();
                                for (i, r) in self.cons.pins.iter_mut().enumerate() {
                                    port_edit(ui, ("cpin", i), &mut r.port, &ports, 120.0);
                                    ui.add(egui::TextEdit::singleline(&mut r.pin).desired_width(56.0).hint_text("pin").font(egui::TextStyle::Monospace));
                                    if fmt.has_iostd() {
                                        egui::ComboBox::from_id_salt(("iostd", i))
                                            .width(104.0)
                                            .selected_text(if r.iostd.is_empty() { "Default".to_string() } else { r.iostd.clone() })
                                            .show_ui(ui, |ui| {
                                                ui.selectable_value(&mut r.iostd, String::new(), "Default");
                                                for s in iostds {
                                                    ui.selectable_value(&mut r.iostd, s.to_string(), *s);
                                                }
                                            });
                                    }
                                    let pulls: &[Pull] = if fmt == ConsFormat::Pcf { &[Pull::Default, Pull::Up, Pull::None] } else { &[Pull::Default, Pull::None, Pull::Up, Pull::Down] };
                                    egui::ComboBox::from_id_salt(("pull", i)).width(86.0).selected_text(r.pull.label()).show_ui(ui, |ui| {
                                        for v in pulls {
                                            ui.selectable_value(&mut r.pull, *v, v.label());
                                        }
                                    });
                                    if fmt.has_drive_slew() {
                                        egui::ComboBox::from_id_salt(("drive", i))
                                            .width(74.0)
                                            .selected_text(if r.drive_ma == 0 { "Default".to_string() } else { format!("{} mA", r.drive_ma) })
                                            .show_ui(ui, |ui| {
                                                ui.selectable_value(&mut r.drive_ma, 0, "Default");
                                                for d in [2u8, 4, 8, 12, 16] {
                                                    ui.selectable_value(&mut r.drive_ma, d, format!("{d} mA"));
                                                }
                                            });
                                        egui::ComboBox::from_id_salt(("slew", i)).width(74.0).selected_text(r.slew.label()).show_ui(ui, |ui| {
                                            for v in [Slew::Default, Slew::Slow, Slew::Fast] {
                                                ui.selectable_value(&mut r.slew, v, v.label());
                                            }
                                        });
                                    }
                                    if theme::icon_button(ui, icon::TRASH, "Remove").clicked() {
                                        remove = Some(i);
                                    }
                                    ui.end_row();
                                }
                            });
                        });
                        if let Some(i) = remove {
                            self.cons.pins.remove(i);
                        }
                    },
                );
                if add_pin {
                    self.cons.pins.push(PinRow::default());
                }
            }

            // ---- Exceptions
            if fmt.has_exceptions() {
                let mut add_ex = false;
                ui.add_space(12.0);
                theme::card_with_header(
                    ui,
                    "Timing exceptions",
                    |ui| {
                        add_ex = theme::ghost_button(ui, icon::PLUS, "Add exception").clicked();
                    },
                    |ui| {
                        if self.cons.exceptions.is_empty() {
                            ui.label(theme::muted("No exceptions. Use them for paths that don't need single-cycle timing."));
                            return;
                        }
                        let mut remove = None;
                        egui::Grid::new("cons_ex").num_columns(6).spacing(Vec2::new(8.0, 6.0)).show(ui, |ui| {
                            for h in ["Type", "Objects", "From", "To", "Delay", ""] {
                                ui.label(theme::small(h));
                            }
                            ui.end_row();
                            for (i, e) in self.cons.exceptions.iter_mut().enumerate() {
                                egui::ComboBox::from_id_salt(("exk", i)).width(100.0).selected_text(e.kind.label()).show_ui(ui, |ui| {
                                    for k in [ExceptionKind::FalsePath, ExceptionKind::MaxDelay, ExceptionKind::AsyncClocks] {
                                        ui.selectable_value(&mut e.kind, k, k.label());
                                    }
                                });
                                if e.kind == ExceptionKind::AsyncClocks {
                                    ui.label(theme::muted("Clocks"));
                                } else {
                                    egui::ComboBox::from_id_salt(("exs", i)).width(72.0).selected_text(e.scope.label()).show_ui(ui, |ui| {
                                        for s in [Scope::Ports, Scope::Clocks, Scope::Cells] {
                                            ui.selectable_value(&mut e.scope, s, s.label());
                                        }
                                    });
                                }
                                ui.add(egui::TextEdit::singleline(&mut e.from).desired_width(96.0).font(egui::TextStyle::Monospace));
                                ui.add(egui::TextEdit::singleline(&mut e.to).desired_width(96.0).font(egui::TextStyle::Monospace));
                                if e.kind == ExceptionKind::MaxDelay {
                                    ui.horizontal(|ui| {
                                        ui.add(egui::DragValue::new(&mut e.ns).range(0.0..=1000.0).speed(0.1).max_decimals(3));
                                        ui.label(theme::muted("ns"));
                                    });
                                } else {
                                    ui.label(theme::faint("—"));
                                }
                                if theme::icon_button(ui, icon::TRASH, "Remove").clicked() {
                                    remove = Some(i);
                                }
                                ui.end_row();
                            }
                        });
                        if let Some(i) = remove {
                            self.cons.exceptions.remove(i);
                        }
                    },
                );
                if add_ex {
                    self.cons.exceptions.push(ExceptionRow { ns: 10.0, ..Default::default() });
                }
            }

            ui.add_space(12.0);
            ui.horizontal(|ui| {
                let label = if replace { format!("Save {target}") } else { "Add to project".to_string() };
                if self.add_button(ui, &label, Some(target.as_str()), blocker.as_deref()) {
                    out.push(GeneratedFile { name: target.clone(), content: emitted.text.clone(), append: !replace });
                    self.existing = None;
                    if !replace {
                        // The rows now live in the file; start fresh so they aren't appended twice.
                        self.cons = ConstraintSet::default();
                        self.cons_message = Some((Status::Pass, format!("Added to {target}.")));
                    }
                }
            });
            if replace {
                hint(ui, &format!("{target} will be rewritten with the rows above; other lines in it are dropped."));
            }
        });

        // ---- Right: checks + preview
        let mut right_ui = right;
        if !emitted.warnings.is_empty() || !conflicts.is_empty() {
            theme::card().show(&mut right_ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(theme::title("Checks"));
                ui.add_space(6.0);
                for c in &conflicts {
                    message(ui, Status::Fail, &format!("{c} is already constrained in {target}. Choose Edit {target} to change it."));
                }
                for w in &emitted.warnings {
                    message(ui, Status::Warn, w);
                }
            });
            right_ui.add_space(12.0);
        }
        let text = if emitted.statements == 0 { String::new() } else { emitted.text.clone() };
        if text.is_empty() {
            theme::card().show(&mut right_ui, |ui| {
                ui.set_width(ui.available_width());
                ui.set_min_height(240.0);
                theme::empty_state(ui, icon::PUSH_PIN, "No constraints yet", "Add clocks and pins on the left to see the file here.", None);
            });
        } else {
            preview_card(&mut right_ui, "cons_preview", "Preview", &target, &text);
        }
    }

    // =========================================================================================
    // Memory
    // =========================================================================================

    fn ui_memory(&mut self, ui: &mut Ui, out: &mut Vec<GeneratedFile>) {
        let fam = self.family();
        let file_name = sanitize_file_name(&self.mem_name, &["hex", "mem"]);
        let (mut left, mut right) = two_panes(ui, 380.0);
        if self.mem_selected >= self.mem.words.len() {
            self.mem_selected = 0;
        }

        scroll_form(&mut left, "mem_form", |ui| {
            theme::card().show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(theme::title("Memory initialization"));
                ui.label(theme::muted("Create a $readmemh file for ROM or RAM contents."));
                ui.add_space(10.0);
                field(ui, "File name", |ui| {
                    ui.add(egui::TextEdit::singleline(&mut self.mem_name).desired_width(220.0).font(egui::TextStyle::Monospace));
                    match &file_name {
                        Some(f) if f != self.mem_name.trim() => hint(ui, &format!("Will be saved as {f}")),
                        Some(_) => {}
                        None => message(ui, Status::Fail, "Enter a file name such as rom_init.hex."),
                    }
                });
                field(ui, "Word width", |ui| {
                    let mut w = self.mem.width;
                    if unit_drag(ui, &mut w, 1..=32, "bits") {
                        self.mem.width = w;
                        let m = self.mem.mask();
                        for v in &mut self.mem.words {
                            *v &= m;
                        }
                    }
                });
                field(ui, "Depth", |ui| {
                    let mut d = self.mem.words.len();
                    if unit_drag(ui, &mut d, 1..=MAX_MEM_WORDS, "words") {
                        self.mem.words.resize(d.max(1), 0);
                    }
                    let bits = self.mem.words.len() * self.mem.width;
                    if portable_only(&self.ctx.flow) {
                        hint(ui, &format!("{bits} bits. Check memory mapping after synthesis."));
                    } else {
                        hint(ui, &format!("{} bits, about {} × {}", bits, bits.div_ceil(fam.ebr_bits()), fam.ebr_name()));
                    }
                });
                field(ui, "Contents", |ui| {
                    ui.horizontal_wrapped(|ui| {
                        let seed = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos() as u64).unwrap_or(0x9E37_79B9);
                        let mask = self.mem.mask();
                        for (how, label, ic) in [
                            (MemFill::Zeros, "Zeros", icon::ERASER),
                            (MemFill::Ramp, "Address ramp", icon::TABLE),
                            (MemFill::Random, "Random", icon::DICE_FIVE),
                            (MemFill::Sine, "Sine table", icon::WAVE_SINE),
                        ] {
                            if theme::button(ui, ic, label).clicked() {
                                fill_words(&mut self.mem.words, mask, how, seed);
                                self.mem_message = None;
                            }
                        }
                        if theme::button(ui, icon::FOLDER_OPEN, "Load file…").clicked() {
                            let mut dlg = rfd::FileDialog::new().add_filter("Memory files", &["hex", "mem", "txt"]);
                            if let Some(d) = self.project_dir() {
                                dlg = dlg.set_directory(d);
                            }
                            if let Some(path) = dlg.pick_file() {
                                self.load_memory_file(&path);
                            }
                        }
                    });
                });
                if let Some((st, m)) = &self.mem_message {
                    message(ui, *st, m);
                }
            });

            ui.add_space(12.0);
            theme::card().show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(theme::title("Selected word"));
                ui.add_space(6.0);
                let last = self.mem.words.len().saturating_sub(1);
                let digits = self.mem.hex_digits();
                field(ui, "Address", |ui| {
                    let mut a = self.mem_selected;
                    ui.horizontal(|ui| {
                        if ui.add(egui::DragValue::new(&mut a).range(0..=last).hexadecimal(4, false, true).prefix("0x")).changed() {
                            self.mem_selected = a;
                        }
                        ui.label(theme::faint(format!("{a} of {}", last)));
                    });
                });
                field(ui, "Value (hex)", |ui| {
                    if self.mem_edit_for != Some(self.mem_selected) {
                        self.mem_edit = format!("{:0digits$X}", self.mem.words[self.mem_selected]);
                        self.mem_edit_for = Some(self.mem_selected);
                    }
                    let r = ui.add(egui::TextEdit::singleline(&mut self.mem_edit).desired_width(120.0).font(egui::TextStyle::Monospace));
                    if r.lost_focus() || (r.has_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter))) {
                        let t = self.mem_edit.trim().trim_start_matches("0x").trim_start_matches("0X").replace('_', "");
                        match u32::from_str_radix(&t, 16) {
                            Ok(v) if v <= self.mem.mask() => {
                                self.mem.words[self.mem_selected] = v;
                                self.mem_message = None;
                            }
                            Ok(_) => self.mem_message = Some((Status::Warn, format!("Value doesn't fit in {} bits.", self.mem.width))),
                            Err(_) => self.mem_message = Some((Status::Warn, "Enter a hexadecimal value.".into())),
                        }
                        self.mem_edit = format!("{:0digits$X}", self.mem.words[self.mem_selected]);
                    }
                    let v = self.mem.words[self.mem_selected];
                    hint(ui, &format!("Decimal {v}"));
                });
            });

            ui.add_space(12.0);
            ui.horizontal(|ui| {
                if self.add_button(ui, "Add to project", file_name.as_deref(), None) {
                    if let Some(n) = &file_name {
                        out.push(GeneratedFile { name: n.clone(), content: self.mem.to_readmemh(), append: false });
                    }
                }
                if let Some(n) = &file_name {
                    if theme::button(ui, icon::COPY, "Copy Verilog").on_hover_text("Copy a ROM declaration that loads this file").clicked() {
                        let snip = format!(
                            "reg [{}:0] rom [0:{}];\ninitial $readmemh(\"{}\", rom);\n",
                            self.mem.width.saturating_sub(1),
                            self.mem.words.len().saturating_sub(1),
                            n
                        );
                        ui.ctx().copy_text(snip);
                    }
                }
            });
            self.replace_note(ui, file_name.as_deref());
        });

        // ---- Right: virtualised word grid
        let p = pal();
        let width = self.mem.width;
        let digits = self.mem.hex_digits();
        let per_row = if width <= 8 { 16 } else if width <= 16 { 8 } else { 4 };
        let rows = self.mem.words.len().div_ceil(per_row);
        let addr_digits = format!("{:X}", self.mem.words.len().saturating_sub(1)).len().max(4);
        theme::card().show(&mut right, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                ui.label(theme::title("Contents"));
                ui.label(theme::faint(format!("{} words × {} bits", self.mem.words.len(), width)));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::icon_button(ui, icon::COPY, "Copy file contents").clicked() {
                        ui.ctx().copy_text(self.mem.to_readmemh());
                    }
                });
            });
            ui.add_space(8.0);
            theme::code_frame().show(ui, |ui| {
                ui.set_width(ui.available_width());
                let font = egui::TextStyle::Monospace.resolve(ui.style());
                let char_w = ui.fonts(|f| f.glyph_width(&font, '0'));
                let row_h = ui.text_style_height(&egui::TextStyle::Monospace) + 6.0;
                let cell_w = char_w * digits as f32 + 10.0;
                let addr_w = char_w * (addr_digits + 2) as f32 + 12.0;
                // Header
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = 2.0;
                    ui.add_sized([addr_w, row_h], egui::Label::new(RichText::new("Address").size(11.0).color(p.text_faint)));
                    for c in 0..per_row {
                        ui.add_sized([cell_w, row_h], egui::Label::new(RichText::new(format!("+{c:X}")).monospace().size(11.0).color(p.text_faint)));
                    }
                    if width <= 8 {
                        ui.add_space(8.0);
                        ui.label(RichText::new("ASCII").size(11.0).color(p.text_faint));
                    }
                });
                egui::ScrollArea::both().id_salt("mem_grid").auto_shrink([false, false]).show_rows(ui, row_h, rows, |ui, range| {
                    for row in range {
                        ui.horizontal(|ui| {
                            ui.spacing_mut().item_spacing.x = 2.0;
                            let base = row * per_row;
                            ui.add_sized(
                                [addr_w, row_h],
                                egui::Label::new(RichText::new(format!("0x{:0addr_digits$X}", base)).monospace().color(p.text_muted)),
                            );
                            let mut ascii = String::new();
                            for c in 0..per_row {
                                let idx = base + c;
                                if idx >= self.mem.words.len() {
                                    break;
                                }
                                let v = self.mem.words[idx];
                                let sel = idx == self.mem_selected;
                                let txt = format!("{:0digits$X}", v);
                                let col = if sel { p.accent } else if v == 0 { p.text_faint } else { p.text };
                                let r = ui.add_sized([cell_w, row_h], egui::SelectableLabel::new(sel, RichText::new(txt).monospace().color(col)));
                                if r.clicked() {
                                    self.mem_selected = idx;
                                }
                                let b = (v & 0xFF) as u8;
                                ascii.push(if (0x20..0x7F).contains(&b) { b as char } else { '.' });
                            }
                            if width <= 8 {
                                ui.add_space(8.0);
                                ui.label(RichText::new(ascii).monospace().color(p.text_muted));
                            }
                        });
                    }
                });
            });
        });
    }

    fn load_memory_file(&mut self, path: &Path) {
        let text = match std::fs::read_to_string(path) {
            Ok(t) => t,
            Err(e) => {
                self.mem_message = Some((Status::Fail, format!("Couldn't read the file: {e}")));
                return;
            }
        };
        match parse_readmemh(&text, MAX_MEM_WORDS) {
            Ok((words, digits)) => {
                let needed = (digits * 4).min(32);
                if needed > self.mem.width {
                    self.mem.width = needed;
                }
                let n = words.len();
                self.mem.words = words;
                let m = self.mem.mask();
                for v in &mut self.mem.words {
                    *v &= m;
                }
                self.mem_selected = 0;
                self.mem_edit_for = None;
                if let Some(name) = path.file_name().and_then(|n| sanitize_file_name(&n.to_string_lossy(), &["hex", "mem"])) {
                    self.mem_name = name;
                }
                self.mem_message = Some((Status::Pass, format!("Loaded {n} words.")));
            }
            Err(e) => self.mem_message = Some((Status::Fail, e)),
        }
    }
}

// =============================================================================================
// UI helpers
// =============================================================================================

/// Splits the remaining area into a fixed-width left pane and a flexible right pane.
fn two_panes(ui: &mut Ui, left_w: f32) -> (Ui, Ui) {
    let full = ui.available_rect_before_wrap();
    let gap = 16.0;
    let lw = left_w.min((full.width() - gap - 300.0).max(full.width() * 0.5)).max(260.0).min(full.width());
    let left_rect = Rect::from_min_size(full.min, Vec2::new(lw, full.height()));
    let right_rect = Rect::from_min_max(Pos2::new((full.min.x + lw + gap).min(full.max.x), full.min.y), full.max);
    ui.advance_cursor_after_rect(full);
    let l = ui.new_child(UiBuilder::new().max_rect(left_rect).layout(Layout::top_down(Align::Min)));
    let r = ui.new_child(UiBuilder::new().max_rect(right_rect).layout(Layout::top_down(Align::Min)));
    (l, r)
}

fn scroll_form(ui: &mut Ui, id: &str, add: impl FnOnce(&mut Ui)) {
    egui::ScrollArea::vertical().id_salt(id).auto_shrink([false, false]).show(ui, |ui| {
        ui.set_width(ui.available_width() - 6.0);
        add(ui);
        ui.add_space(8.0);
    });
}

fn field(ui: &mut Ui, label: &str, add: impl FnOnce(&mut Ui)) {
    theme::field_label(ui, label);
    add(ui);
    ui.add_space(8.0);
}

fn hint(ui: &mut Ui, text: &str) {
    ui.add(egui::Label::new(theme::small(text)).wrap());
}

fn message(ui: &mut Ui, status: Status, text: &str) {
    let p = pal();
    let col = match status {
        Status::Fail => p.danger,
        Status::Warn => p.warning,
        Status::Pass => p.success,
        _ => p.text_muted,
    };
    ui.horizontal_top(|ui| {
        ui.spacing_mut().item_spacing.x = 6.0;
        ui.label(RichText::new(status.icon()).color(status.color()));
        ui.add(egui::Label::new(RichText::new(text).size(12.5).color(col)).wrap());
    });
}

/// MHz input. Returns true when changed.
fn mhz_input(ui: &mut Ui, v: &mut f64, range: std::ops::RangeInclusive<f64>) -> bool {
    ui.horizontal(|ui| {
        let r = ui.add(egui::DragValue::new(v).range(range).speed(0.1).min_decimals(1).max_decimals(4));
        ui.label(theme::muted("MHz"));
        r.changed()
    })
    .inner
}

fn unit_drag<T: egui::emath::Numeric>(ui: &mut Ui, v: &mut T, range: std::ops::RangeInclusive<T>, unit: &str) -> bool {
    ui.horizontal(|ui| {
        let r = ui.add(egui::DragValue::new(v).range(range).speed(0.25));
        if !unit.is_empty() {
            ui.label(theme::muted(unit));
        }
        r.changed()
    })
    .inner
}

fn pow2_combo(ui: &mut Ui, id: &str, v: &mut usize, min: usize, max: usize, unit: &str) {
    ui.horizontal(|ui| {
        egui::ComboBox::from_id_salt(id).selected_text(v.to_string()).width(90.0).show_ui(ui, |ui| {
            let mut d = min;
            while d <= max {
                ui.selectable_value(v, d, d.to_string());
                d *= 2;
            }
        });
        ui.label(theme::muted(unit));
    });
}

/// Port name field with a drop-down of the design's ports.
fn port_edit(ui: &mut Ui, id: impl std::hash::Hash, port: &mut String, ports: &[String], width: f32) {
    ui.horizontal(|ui| {
        ui.spacing_mut().item_spacing.x = 2.0;
        ui.add(egui::TextEdit::singleline(port).desired_width(width).hint_text("port").font(egui::TextStyle::Monospace));
        if !ports.is_empty() {
            egui::ComboBox::from_id_salt(id).width(18.0).selected_text("").show_ui(ui, |ui| {
                for p in ports.iter().take(512) {
                    ui.selectable_value(port, p.clone(), p);
                }
            });
        }
    });
}

fn list_item(ui: &mut Ui, selected: bool, title: &str, sub: &str) -> bool {
    let p = pal();
    let id = ui.id().with(("ip_item", title));
    let hovered = ui.ctx().read_response(id).map(|r| r.hovered()).unwrap_or(false);
    let fill = if selected {
        p.accent_soft
    } else if hovered {
        p.surface_alt
    } else {
        Color32::TRANSPARENT
    };
    let frame = egui::Frame::none()
        .fill(fill)
        .rounding(Rounding::same(6.0))
        .inner_margin(Margin::symmetric(10.0, 6.0))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.spacing_mut().item_spacing.y = 1.0;
            ui.label(RichText::new(title).font(theme::medium(13.5)).color(if selected { p.accent } else { p.text }));
            ui.add(egui::Label::new(theme::small(sub)).wrap());
        });
    let resp = ui.interact(frame.response.rect, id, Sense::click());
    if resp.hovered() {
        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
    }
    resp.clicked()
}

/// Read-only code preview with a copy button.
fn preview_card(ui: &mut Ui, id: &str, title: &str, file_name: &str, text: &str) -> egui::Response {
    theme::card()
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.horizontal(|ui| {
                ui.label(theme::title(title));
                if !file_name.is_empty() {
                    ui.label(theme::faint(file_name));
                }
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::icon_button(ui, icon::COPY, "Copy to clipboard").clicked() {
                        ui.ctx().copy_text(text.to_string());
                    }
                });
            });
            ui.add_space(8.0);
            theme::code_frame().show(ui, |ui| {
                ui.set_width(ui.available_width());
                let h = (ui.available_height() - 4.0).max(200.0);
                egui::ScrollArea::both().id_salt(id).auto_shrink([false, false]).max_height(h).show(ui, |ui| {
                    ui.add(egui::Label::new(RichText::new(text).monospace().color(pal().text)).selectable(true).extend());
                });
            });
        })
        .response
}

// =============================================================================================
// Tests
// =============================================================================================

#[cfg(test)]
mod tests {
    use super::*;

    fn ice40(s: &PllSolution) -> (u32, u32, u32, u32) {
        match s.params {
            Some(PllParams::Ice40 { divr, divf, divq, filter_range }) => (divr, divf, divq, filter_range),
            other => panic!("expected iCE40 params, got {other:?}"),
        }
    }

    fn ehx(s: &PllSolution) -> (u32, u32, u32) {
        match s.params {
            Some(PllParams::Ehx { clki_div, clkfb_div, clkop_div }) => (clki_div, clkfb_div, clkop_div),
            other => panic!("expected EHX params, got {other:?}"),
        }
    }

    #[test]
    fn ice40_12_to_48_matches_icepll() {
        let s = solve_pll(Family::Ice40, 12.0, 48.0);
        assert!(s.is_valid(), "{:?}", s.errors);
        assert_eq!(ice40(&s), (0, 63, 4, 1));
        assert!((s.vco_mhz - 768.0).abs() < 1e-9);
        assert!((s.achieved_mhz - 48.0).abs() < 1e-9);
    }

    #[test]
    fn ice40_solutions_respect_limits() {
        let lim = pll_limits(Family::Ice40).unwrap();
        for fin in [10.0, 12.0, 16.0, 25.0, 50.0, 100.0] {
            for fout in [16.0, 24.0, 33.0, 48.0, 60.0, 100.0, 133.0, 200.0, 275.0] {
                let s = solve_pll(Family::Ice40, fin, fout);
                assert!(s.is_valid(), "{fin}->{fout}: {:?}", s.errors);
                let (divr, divf, divq, fr) = ice40(&s);
                let pfd = fin / (divr + 1) as f64;
                let vco = pfd * (divf + 1) as f64;
                let out = vco / (1u32 << divq) as f64;
                assert!(pfd >= lim.pfd.0 && pfd <= lim.pfd.1);
                assert!(vco >= lim.vco.0 && vco <= lim.vco.1);
                assert!((out - s.achieved_mhz).abs() < 1e-9);
                assert!(divr <= 15 && divf <= 127 && (1..=6).contains(&divq));
                assert_eq!(fr, ice40_filter_range(pfd));
                assert!((out - fout).abs() / fout < 0.02, "{fin}->{fout} gave {out}");
            }
        }
    }

    #[test]
    fn ecp5_matches_ecppll() {
        // Reference values from the bundled ecppll (fpgaflow-pll-ecp5).
        let s = solve_pll(Family::Ecp5, 25.0, 100.0);
        assert_eq!(ehx(&s), (1, 4, 6));
        assert!((s.vco_mhz - 600.0).abs() < 1e-9);
        let s = solve_pll(Family::Ecp5, 12.0, 48.0);
        assert_eq!(ehx(&s), (1, 4, 12));
        assert!((s.vco_mhz - 576.0).abs() < 1e-9);
    }

    #[test]
    fn ehx_solutions_respect_limits() {
        for fam in [Family::Ecp5, Family::MachXo2] {
            let lim = pll_limits(fam).unwrap();
            for fin in [10.0, 12.0, 25.0, 50.0, 100.0] {
                for fout in [8.0, 20.0, 48.0, 65.0, 100.0, 125.0, 200.0, 333.0] {
                    let s = solve_pll(fam, fin, fout);
                    assert!(s.params.is_some(), "{fam:?} {fin}->{fout}: {:?}", s.errors);
                    let (ci, fb, op) = ehx(&s);
                    let pfd = fin / ci as f64;
                    let out = pfd * fb as f64;
                    let vco = out * op as f64;
                    assert!(pfd >= lim.pfd.0 - 1e-9 && pfd <= lim.pfd.1 + 1e-9);
                    assert!(vco >= lim.vco.0 - 1e-9 && vco <= lim.vco.1 + 1e-9, "{fam:?} vco {vco}");
                    assert!(fam != Family::Ecp5 || fb <= 80);
                    // Must be as close as an exhaustive search over every legal divider.
                    let (ci_max, fb_max) = if fam == Family::Ecp5 { (128u32, 80u32) } else { (128, 128) };
                    let mut best = f64::MAX;
                    for a in 1..=ci_max {
                        for b in 1..=fb_max {
                            for c in 1..=128u32 {
                                let p = fin / a as f64;
                                let o = p * b as f64;
                                let v = o * c as f64;
                                if p >= lim.pfd.0 && p <= lim.pfd.1 && v >= lim.vco.0 && v <= lim.vco.1 && o >= lim.fout.0 && o <= lim.fout.1 {
                                    best = best.min((o - fout).abs());
                                }
                            }
                        }
                    }
                    assert!((out - fout).abs() <= best + 1e-9, "{fam:?} {fin}->{fout} gave {out}, best error {best}");
                }
            }
        }
    }

    #[test]
    fn out_of_range_is_reported() {
        let s = solve_pll(Family::Ice40, 5.0, 48.0);
        assert!(!s.is_valid());
        assert!(s.errors[0].contains("10–133 MHz"));
        let s = solve_pll(Family::Ice40, 12.0, 500.0);
        assert!(!s.is_valid());
        let s = solve_pll(Family::Nexus, 12.0, 48.0);
        assert!(!s.is_valid());
        let cfg = PllConfig { family: Family::Nexus, ..Default::default() };
        assert!(generate_pll(&cfg, &s).is_err());
    }

    #[test]
    fn pll_hdl_uses_family_primitives() {
        for (fam, prim) in [(Family::Ice40, "SB_PLL40_CORE"), (Family::Ecp5, "EHXPLLL"), (Family::MachXo2, "EHXPLLJ")] {
            for hdl in [Hdl::Verilog, Hdl::Vhdl] {
                let (fi, fo) = pll_default_freqs(fam);
                let cfg = PllConfig { family: fam, hdl, fin_mhz: fi, fout_mhz: fo, ..Default::default() };
                let s = solve_pll(fam, fi, fo);
                let code = generate_pll(&cfg, &s).unwrap();
                assert!(code.contains(prim), "{fam:?} {hdl:?}");
                assert!(!code.contains('@'), "unfilled placeholder in {fam:?} {hdl:?}");
                if fam != Family::Ice40 {
                    assert!(code.contains("CLKFB"));
                }
            }
        }
        let cfg = PllConfig { use_pad: true, ..Default::default() };
        let s = solve_pll(Family::Ice40, 12.0, 48.0);
        let v = generate_pll(&cfg, &s).unwrap();
        assert!(v.contains("SB_PLL40_PAD") && v.contains(".PACKAGEPIN(clk_in)"));
        assert!(v.contains(".DIVF(7'b0111111)") && v.contains(".DIVQ(3'b100)") && v.contains(".FILTER_RANGE(3'b001)"));
    }

    #[test]
    fn idents_and_file_names() {
        assert!(validate_ident("sys_pll").is_ok());
        assert!(validate_ident("1pll").is_err());
        assert!(validate_ident("my__pll").is_err());
        assert!(validate_ident("entity").is_err());
        assert!(validate_ident("a b").is_err());
        assert_eq!(sanitize_file_name("../x.hex", &["hex", "mem"]).as_deref(), Some("x.hex"));
        assert_eq!(sanitize_file_name("..\\..\\evil.mem", &["hex", "mem"]).as_deref(), Some("evil.mem"));
        assert_eq!(sanitize_file_name("rom", &["hex", "mem"]).as_deref(), Some("rom.hex"));
        assert_eq!(sanitize_file_name("rom.exe", &["hex"]).as_deref(), Some("rom_exe.hex"));
        assert_eq!(sanitize_file_name("..", &["hex"]), None);
        assert_eq!(sanitize_file_name("my rom.HEX", &["hex"]).as_deref(), Some("my_rom.hex"));
        assert_eq!(sanitize_file_name("nul.hex", &["hex"]).as_deref(), Some("nul_file.hex"));
        for n in ["a/b/../../c.hex", "/abs/x.hex", "D:\\x\\y.hex", ".hidden.hex"] {
            let s = sanitize_file_name(n, &["hex"]).unwrap();
            assert!(!s.contains('/') && !s.contains('\\') && !s.contains("..") && !s.starts_with('.'), "{n} -> {s}");
        }
    }

    #[test]
    fn hub_starts_without_sample_data() {
        let h = WizardsHub::default();
        assert!(h.cons.is_empty());
        assert!(h.mem.words.iter().all(|w| *w == 0));
    }

    #[test]
    fn pcf_reports_what_it_cannot_express() {
        let set = ConstraintSet {
            clocks: vec![ClockRow { port: "clk".into(), mhz: 12.0 }],
            pins: vec![
                PinRow { port: "clk".into(), pin: "35".into(), ..Default::default() },
                PinRow { port: "btn".into(), pin: "10".into(), pull: Pull::Up, drive_ma: 8, slew: Slew::Fast, iostd: "LVCMOS18".into() },
                PinRow { port: "led[0]".into(), pin: "".into(), ..Default::default() },
            ],
            exceptions: vec![ExceptionRow { kind: ExceptionKind::FalsePath, from: "rst".into(), ..Default::default() }],
        };
        let o = emit_constraints(ConsFormat::Pcf, &set, "");
        assert!(o.text.contains("set_io clk 35\n"));
        assert!(o.text.contains("set_io -pullup yes btn 10\n"));
        assert!(o.text.contains("set_frequency clk 12\n"));
        assert!(!o.text.contains("led"));
        let w = o.warnings.join("\n");
        assert!(w.contains("drive"), "{w}");
        assert!(w.contains("slew"), "{w}");
        assert!(w.contains("I/O standards"), "{w}");
        assert!(w.contains("exception"), "{w}");
        assert!(w.contains("led[0]"), "{w}");
    }

    #[test]
    fn lpf_pdc_sdc_round_trip() {
        let set = ConstraintSet {
            clocks: vec![ClockRow { port: "clk".into(), mhz: 25.0 }],
            pins: vec![PinRow { port: "led[1]".into(), pin: "B2".into(), iostd: "LVCMOS33".into(), pull: Pull::Down, drive_ma: 8, slew: Slew::Slow }],
            exceptions: vec![],
        };
        for fmt in [ConsFormat::Lpf, ConsFormat::Pdc] {
            let o = emit_constraints(fmt, &set, "hdr");
            assert!(o.warnings.is_empty(), "{fmt:?}: {:?}", o.warnings);
            let back = parse_constraints(fmt, &o.text);
            assert_eq!(back.pins, set.pins, "{fmt:?}\n{}", o.text);
            assert_eq!(back.clocks.len(), 1);
            assert!((back.clocks[0].mhz - 25.0).abs() < 1e-3);
        }
        let lpf = emit_constraints(ConsFormat::Lpf, &set, "").text;
        assert!(lpf.contains("LOCATE COMP \"led[1]\" SITE \"B2\";"));
        assert!(lpf.contains("IOBUF PORT \"led[1]\" IO_TYPE=LVCMOS33 PULLMODE=DOWN DRIVE=8 SLEWRATE=SLOW;"));
        assert!(lpf.contains("FREQUENCY PORT \"clk\" 25 MHZ;"));

        let mut set2 = set.clone();
        set2.exceptions.push(ExceptionRow { kind: ExceptionKind::MaxDelay, scope: Scope::Ports, from: "a".into(), to: "b".into(), ns: 5.0 });
        set2.exceptions.push(ExceptionRow { kind: ExceptionKind::AsyncClocks, scope: Scope::Clocks, from: "c1".into(), to: "c2".into(), ns: 0.0 });
        let sdc = emit_constraints(ConsFormat::Sdc, &set2, "");
        assert!(sdc.text.contains("set_max_delay 5 -from [get_ports {a}] -to [get_ports {b}]"));
        assert!(sdc.text.contains("set_clock_groups -asynchronous -group [get_clocks {c1}] -group [get_clocks {c2}]"));
        assert!(sdc.warnings.iter().any(|w| w.contains("pin assignment")));
        let back = parse_constraints(ConsFormat::Sdc, &sdc.text);
        assert_eq!(back.exceptions, set2.exceptions);
        let lpf2 = emit_constraints(ConsFormat::Lpf, &set2, "");
        assert!(lpf2.warnings.iter().any(|w| w.contains("exceptions")));
    }

    #[test]
    fn pcf_import_handles_flags() {
        let s = parse_constraints(ConsFormat::Pcf, "set_io -nowarn -pullup yes btn 10 # c\nset_io clk 35\nset_frequency clk 12.5\n");
        assert_eq!(s.pins.len(), 2);
        assert_eq!(s.pins[0].port, "btn");
        assert_eq!(s.pins[0].pin, "10");
        assert_eq!(s.pins[0].pull, Pull::Up);
        assert_eq!(s.clocks[0].mhz, 12.5);
    }

    #[test]
    fn readmemh_format_and_parse() {
        let m = MemoryImage { width: 12, words: vec![0x1, 0xABC, 0xFFF] };
        assert_eq!(m.to_readmemh(), "001\nABC\nFFF\n");
        let m1 = MemoryImage { width: 1, words: vec![1, 0] };
        assert_eq!(m1.to_readmemh(), "1\n0\n");
        let m32 = MemoryImage { width: 32, words: vec![0xDEADBEEF] };
        assert_eq!(m32.to_readmemh(), "DEADBEEF\n");
        let (w, d) = parse_readmemh("// header\n01 02 /* x */ 03\n@10 ff\n", 1024).unwrap();
        assert_eq!(w.len(), 0x11);
        assert_eq!(&w[..3], &[1, 2, 3]);
        assert_eq!(w[0x10], 0xFF);
        assert_eq!(d, 2);
        assert!(parse_readmemh("zz_q", 16).is_err());
        assert!(parse_readmemh("@20 1", 16).is_err());
    }

    #[test]
    fn fills_stay_in_range() {
        for how in [MemFill::Zeros, MemFill::Ramp, MemFill::Random, MemFill::Sine] {
            let mut w = vec![0u32; 300];
            fill_words(&mut w, 0x3F, how, 12345);
            assert!(w.iter().all(|v| *v <= 0x3F), "{how:?}");
        }
    }

    #[test]
    fn every_ip_core_generates() {
        for k in IpKind::ALL {
            for hdl in [Hdl::Verilog, Hdl::Vhdl] {
                let cfg = IpConfig { kind: k, hdl, name: k.default_name().into(), init_file: "rom_init.hex".into(), ..Default::default() };
                let g = generate_ip(&cfg).unwrap_or_else(|e| panic!("{k:?} {hdl:?}: {e}"));
                assert!(!g.code.contains('@') || g.code.contains("@(posedge"), "placeholder left in {k:?} {hdl:?}");
                assert!(!g.code.contains("@NAME@") && !g.code.contains("@W@"));
                assert!(g.code.contains(k.default_name()));
                let prefix = if hdl == Hdl::Vhdl { "--" } else { "//" };
                assert!(g.code.contains(&format!("{prefix} SPDX-License-Identifier: ISC")));
                assert!(g.code.contains("Permission to use, copy, modify"));
            }
        }
        let bad = IpConfig { kind: IpKind::Uart, clk_mhz: 1.0, baud: 3_000_000, ..Default::default() };
        assert!(generate_ip(&bad).is_err());
    }

    #[test]
    fn ui_renders_in_both_themes() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        for mode in [theme::ThemeMode::Dark, theme::ThemeMode::Light] {
            theme::apply(&ctx, mode, 1.0);
            let mut hub = WizardsHub::default();
            hub.set_context(WizardContext {
                flow: "ecp5".into(),
                project_dir: None,
                top_ports: vec![WizardPort::scalar("clk", true), WizardPort::vector("led", 3, 0, false)],
                ..Default::default()
            });
            for tab in [WizardTab::Library, WizardTab::Diagram, WizardTab::Clocking, WizardTab::IpCores, WizardTab::Constraints, WizardTab::Memory] {
                hub.tab = tab;
                for _ in 0..2 {
                    let _ = ctx.run(egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1400.0, 900.0))), ..Default::default() }, |ctx| {
                        egui::CentralPanel::default().show(ctx, |ui| {
                            let files = hub.ui(ui);
                            assert!(files.is_empty());
                        });
                    });
                }
            }
            hub.pll.family = Family::Nexus;
            hub.tab = WizardTab::Clocking;
            let _ = ctx.run(egui::RawInput::default(), |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    hub.ui(ui);
                });
            });
        }
        theme::apply(&ctx, theme::ThemeMode::Dark, 1.0);
    }

    #[test]
    fn memory_tab_visible_on_series7_and_gowin_and_constraints_uses_top_ports() {
        for flow in ["artix7", "spartan7", "kintex7", "zynq7", "gowin"] {
            let tabs = visible_tabs(flow);
            assert!(tabs.iter().any(|(t, _)| *t == WizardTab::Memory), "{flow}: {tabs:?}");
            assert!(!tabs.iter().any(|(t, _)| *t == WizardTab::Clocking), "{flow}: {tabs:?}");
            assert!(!tabs.iter().any(|(t, _)| *t == WizardTab::Constraints), "{flow}: {tabs:?}");
        }
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        for flow in ["artix7", "gowin"] {
            let mut hub = WizardsHub::default();
            hub.set_context(WizardContext {
                flow: flow.into(),
                ..Default::default()
            });
            hub.tab = WizardTab::Memory;
            let out = ctx.run(
                egui::RawInput {
                    screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1200.0, 800.0))),
                    ..Default::default()
                },
                |ctx| {
                    egui::CentralPanel::default().show(ctx, |ui| {
                        hub.ui(ui);
                    });
                },
            );
            assert_eq!(hub.tab, WizardTab::Memory, "Memory tab must stay open on {flow}");
            let texts: Vec<String> = out
                .shapes
                .into_iter()
                .filter_map(|s| match s.shape {
                    egui::Shape::Text(t) => Some(t.galley.text().to_owned()),
                    _ => None,
                })
                .collect();
            assert!(texts.iter().any(|s| s == "Memory"), "{flow}: {texts:?}");
            assert!(
                !texts.iter().any(|s| s.contains("4 Kbit EBR")),
                "{flow} should not show iCE40 EBR hint: {texts:?}"
            );
        }

        // On Lattice flows with populated top_ports, Constraints shows "Add design ports".
        let mut hub = WizardsHub::default();
        hub.set_context(WizardContext {
            flow: "ice40".into(),
            top_ports: vec![
                WizardPort::scalar("clk", true),
                WizardPort::vector("led", 1, 0, false),
                WizardPort::vector("bus", 15, 8, true),
            ],
            ..Default::default()
        });
        assert_eq!(
            port_bits(&hub.ctx.top_ports),
            vec![
                "clk",
                "led[1]",
                "led[0]",
                "bus[15]",
                "bus[14]",
                "bus[13]",
                "bus[12]",
                "bus[11]",
                "bus[10]",
                "bus[9]",
                "bus[8]",
            ]
        );
        assert_eq!(
            WizardPort::vector("asc", 8, 11, true).bit_names(),
            vec!["asc[8]", "asc[9]", "asc[10]", "asc[11]"]
        );
        assert_eq!(WizardPort::vector("one", 0, 0, true).bit_names(), vec!["one[0]"]);

        // Oversized (>1024) and parameterized/unresolved vectors must NOT emit bare scalar pin names.
        let huge = WizardPort::vector("huge", 2047, 0, true);
        assert_eq!(huge.width(), Some(2048));
        assert!(huge.bit_names().is_empty(), "oversized vector must not collapse to bare scalar");
        assert!(
            huge.skip_reason().is_some_and(|s| s.contains("huge") && s.contains("2048")),
            "{:?}",
            huge.skip_reason()
        );
        let unresolved = WizardPort {
            name: "dyn_bus".into(),
            range: None,
            unresolved_range: true,
            is_input: true,
        };
        assert_eq!(unresolved.width(), None);
        assert!(unresolved.bit_names().is_empty(), "unresolved vector must not collapse to bare scalar");
        assert!(
            unresolved.skip_reason().is_some_and(|s| s.contains("dyn_bus") && s.contains("parameterized")),
            "{:?}",
            unresolved.skip_reason()
        );
        let max_ok = WizardPort::vector("max_ok", 1023, 0, true);
        assert_eq!(max_ok.bit_names().len(), 1024);
        assert!(max_ok.skip_reason().is_none());

        hub.set_context(WizardContext {
            flow: "ice40".into(),
            top_ports: vec![
                WizardPort::scalar("clk", true),
                huge,
                unresolved,
            ],
            ..Default::default()
        });
        assert_eq!(port_bits(&hub.ctx.top_ports), vec!["clk"]);
        hub.tab = WizardTab::Constraints;
        let out = ctx.run(
            egui::RawInput {
                screen_rect: Some(Rect::from_min_size(Pos2::ZERO, Vec2::new(1200.0, 800.0))),
                ..Default::default()
            },
            |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| {
                    hub.ui(ui);
                });
            },
        );
        let texts: Vec<String> = out
            .shapes
            .into_iter()
            .filter_map(|s| match s.shape {
                egui::Shape::Text(t) => Some(t.galley.text().to_owned()),
                _ => None,
            })
            .collect();
        assert!(texts.iter().any(|s| s.contains("Add design ports")), "{texts:?}");
        assert!(
            texts.iter().any(|s| s.contains("Skipped oversized/parameterized") && s.contains("huge") && s.contains("dyn_bus")),
            "Constraints UI must surface skipped vector diagnostic: {texts:?}"
        );
    }

    /// Writes sample constraint files (for manual place-and-route checks) to
    /// `%TEMP%/fpgaflow_wizard_check/cons_*`.
    #[test]
    #[ignore]
    fn dump_constraint_samples() {
        let dir = std::env::temp_dir().join("fpgaflow_wizard_check");
        std::fs::create_dir_all(&dir).unwrap();
        let mk = |clk_pin: &str, led_pin: &str, std: &str| ConstraintSet {
            clocks: vec![ClockRow { port: "clk".into(), mhz: 25.0 }],
            pins: vec![
                PinRow { port: "clk".into(), pin: clk_pin.into(), iostd: std.into(), ..Default::default() },
                PinRow { port: "led".into(), pin: led_pin.into(), iostd: std.into(), pull: Pull::None, drive_ma: if std.is_empty() { 0 } else { 8 }, slew: if std.is_empty() { Slew::Default } else { Slew::Slow } },
            ],
            exceptions: vec![],
        };
        for (fmt, file, set) in [
            (ConsFormat::Pcf, "cons_ice40.pcf", mk("J3", "B5", "")),
            (ConsFormat::Lpf, "cons_ecp5.lpf", mk("G2", "B2", "LVCMOS33")),
            (ConsFormat::Lpf, "cons_machxo2.lpf", mk("C8", "B8", "LVCMOS33")),
            (ConsFormat::Pdc, "cons_nexus.pdc", mk("L16", "E17", "LVCMOS33")),
        ] {
            let o = emit_constraints(fmt, &set, "Generated by LogicRook Studio");
            std::fs::write(dir.join(file), &o.text).unwrap();
            println!("{file}:
{}{:?}", o.text, o.warnings);
        }
    }

    /// Manual check against the bundled toolchain:
    /// `cargo test --lib wizards::tests::toolchain_accepts_generated_hdl -- --ignored --nocapture`
    /// Writes every generated file to a temp dir and runs iverilog, yosys (synth_<family>)
    /// and ghdl on it.
    #[test]
    #[ignore]
    fn toolchain_accepts_generated_hdl() {
        use std::process::Command;
        let repo = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = crate::engine::NativeToolchain::detect(repo).expect("Studio toolchain not found");
        let root = tc.root;
        let yosys = tc.synth.expect("synthesis tool required for wizard checks");
        let ghdl = tc.ghdl.expect("GHDL required for wizard checks");
        let iverilog = tc.iverilog.expect("Icarus Verilog required for wizard checks");
        let dir = crate::engine::new_run_dir("wizard_test").unwrap();
        std::fs::write(dir.join("rom_init.hex"), MemoryImage { width: 8, words: (0..512).map(|i| i & 0xFF).collect() }.to_readmemh()).unwrap();
        let ghdl_prefix = crate::engine::ghdl_prefix_for_exe(&ghdl);
        let mut failures = Vec::new();
        let run = |cmd: &mut Command, what: &str, failures: &mut Vec<String>| {
            cmd.current_dir(&dir).env("YOSYS_DATDIR", root.join("share").join("yosys"));
            if let Some(ref prefix) = ghdl_prefix {
                cmd.env("GHDL_PREFIX", prefix);
            }
            #[cfg(windows)]
            if cmd.get_program() == yosys.as_os_str() {
                if let Some(temp) = crate::engine::synthesis_temp_alias(&std::env::temp_dir()) {
                    cmd.env("TEMP", &temp).env("TMP", &temp);
                }
            }
            let o = cmd.output().expect("launch");
            let ok = o.status.success();
            println!("{} {what}", if ok { "PASS" } else { "FAIL" });
            if !ok {
                failures.push(format!("{what}\n{}\n{}", String::from_utf8_lossy(&o.stdout).lines().rev().take(15).collect::<Vec<_>>().join("\n"), String::from_utf8_lossy(&o.stderr)));
            }
        };
        let ghdl_synth = |file: &str, name: &str| {
            let mut cmd = Command::new(&ghdl);
            cmd.current_dir(&dir);
            if let Some(ref prefix) = ghdl_prefix {
                cmd.env("GHDL_PREFIX", prefix);
            }
            cmd.args(["--synth", "--std=08", "--out=verilog", file, "-e", name]).output().unwrap()
        };
        let synth_cmd = |fam: Family, top: &str| match fam {
            Family::Ice40 => format!("synth_ice40 -top {top}"),
            Family::Ecp5 => format!("synth_ecp5 -top {top}"),
            Family::MachXo2 => format!("synth_lattice -family xo2 -top {top}"),
            Family::Nexus => format!("synth_nexus -top {top}"),
        };
        // PLLs
        for fam in [Family::Ice40, Family::Ecp5, Family::MachXo2] {
            for (pad, rst) in [(false, false), (true, true)] {
                if pad && fam != Family::Ice40 {
                    continue;
                }
                for hdl in [Hdl::Verilog, Hdl::Vhdl] {
                    let (fi, fo) = pll_default_freqs(fam);
                    let name = format!("pll_{}_{}{}", fam.label().replace('/', "").to_lowercase(), if pad { "pad" } else { "core" }, if rst { "_rst" } else { "" });
                    let cfg = PllConfig { family: fam, name: name.clone(), fin_mhz: fi, fout_mhz: fo, hdl, use_pad: pad, reset_port: rst };
                    let code = generate_pll(&cfg, &solve_pll(fam, fi, fo)).unwrap();
                    let file = format!("{name}.{}", hdl.ext());
                    std::fs::write(dir.join(&file), &code).unwrap();
                    if hdl == Hdl::Verilog {
                        run(Command::new(&yosys).args(["-q", "-p", &format!("read_verilog {file}; {}", synth_cmd(fam, &name))]), &format!("yosys {file}"), &mut failures);
                    } else {
                        run(Command::new(&ghdl).args(["-a", "--std=08", &file]), &format!("ghdl -a {file}"), &mut failures);
                        let vout = format!("{name}_ghdl.v");
                        let o = ghdl_synth(&file, &name);
                        if o.status.success() {
                            std::fs::write(dir.join(&vout), &o.stdout).unwrap();
                            run(Command::new(&yosys).args(["-q", "-p", &format!("read_verilog {vout}; {}", synth_cmd(fam, &name))]), &format!("ghdl --synth + yosys {file}"), &mut failures);
                        } else {
                            failures.push(format!("ghdl --synth {file}: {}", String::from_utf8_lossy(&o.stderr)));
                        }
                    }
                }
            }
        }
        // IP cores
        for k in IpKind::ALL {
            for mode in 0..4u8 {
                if mode > 0 && k != IpKind::SpiMaster {
                    continue;
                }
                for hdl in [Hdl::Verilog, Hdl::Vhdl] {
                    let name = format!("{}_m{mode}", k.default_name());
                    let cfg = IpConfig { kind: k, hdl, name: name.clone(), spi_mode: mode, init_file: if k == IpKind::DualPortRam { "rom_init.hex".into() } else { String::new() }, channels: 3, ..Default::default() };
                    let code = generate_ip(&cfg).unwrap().code;
                    let file = format!("{name}.{}", hdl.ext());
                    std::fs::write(dir.join(&file), &code).unwrap();
                    if hdl == Hdl::Verilog {
                        run(Command::new(&iverilog).args(["-g2012", "-Wall", "-o", &format!("{name}.vvp"), &file]), &format!("iverilog {file}"), &mut failures);
                        for fam in [Family::Ice40, Family::Ecp5, Family::MachXo2, Family::Nexus] {
                            run(Command::new(&yosys).args(["-q", "-p", &format!("read_verilog {file}; {}", synth_cmd(fam, &name))]), &format!("yosys {file} ({})", fam.label()), &mut failures);
                        }
                    } else {
                        run(Command::new(&ghdl).args(["-a", "--std=08", &file]), &format!("ghdl -a {file}"), &mut failures);
                        let o = ghdl_synth(&file, &name);
                        if o.status.success() {
                            let vout = format!("{name}_ghdl.v");
                            std::fs::write(dir.join(&vout), &o.stdout).unwrap();
                            run(Command::new(&yosys).args(["-q", "-p", &format!("read_verilog {vout}; synth_ice40 -top {name}")]), &format!("ghdl --synth + yosys {file}"), &mut failures);
                        } else {
                            failures.push(format!("ghdl --synth {file}: {}", String::from_utf8_lossy(&o.stderr)));
                        }
                    }
                }
            }
        }
        assert!(failures.is_empty(), "{} failures:\n{}", failures.len(), failures.join("\n---\n"));
    }
}
