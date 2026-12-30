// SPDX-License-Identifier: MPL-2.0
//! Timing analyzer and netlist summary view.
//!
//! The final iCE40 path comes from icetime (`timing.txt`). The nextpnr log (`best.log`) provides per-clock
//! Fmax, the critical path reports (clock-to-clock and cross-domain), unconstrained I/O delays
//! and the endpoint slack histogram. The netlist summary comes from `post_pnr.json`
//! (falling back to `synth.json`).

use crate::chip_planner::{CellKind, CrossProbeAction};
use crate::core::BuildReport;
use crate::theme::{self, icon, pal, Status};
use eframe::egui;
use egui::{Align, Align2, Color32, FontId, Layout, Pos2, Rect, RichText, Rounding, Sense, Stroke, Vec2};
use serde_json::Value;
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Instant, SystemTime};

// =============================================================================================
// Timing log model
// =============================================================================================

/// A source location from a nextpnr "Defined in:" block (`src/top.v:11.13-11.16`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SourceLoc {
    pub file: String,
    pub line: usize,
}

impl SourceLoc {
    /// True for locations inside the toolchain's techmap libraries (not user code).
    pub fn is_library(&self) -> bool {
        let f = self.file.replace('\\', "/").to_ascii_lowercase();
        f.contains("/share/yosys/") || f.contains("/techlibs/") || f.contains("cells_map.v") || f.contains("cells_sim.v")
    }

    pub fn file_name(&self) -> &str {
        self.file.rsplit(['/', '\\']).next().unwrap_or(&self.file)
    }
}

/// One stage of a critical path.
#[derive(Clone, Debug, Default)]
pub struct TimingHop {
    /// Incremental delay of this stage.
    pub delta_ns: f64,
    /// Cumulative delay at the end of this stage.
    pub total_ns: f64,
    pub is_net: bool,
    /// Stage type as reported by nextpnr: `clk-to-q`, `logic`, `routing`, `setup`, `source`.
    pub kind_tag: String,
    /// Element plus location, e.g. `crc[1][15] (2,4) -> (7,4)` (kept for text reports).
    pub detail: String,
    /// Cell pin (`cell.PORT`) or net name.
    pub element: String,
    /// Sink pin for routing stages.
    pub sink: String,
    pub from_xy: Option<(i32, i32)>,
    pub to_xy: Option<(i32, i32)>,
    pub defined_in: Vec<SourceLoc>,
}

impl TimingHop {
    pub fn kind_label(&self) -> &str {
        match self.kind_tag.as_str() {
            "clk-to-q" => "Clock to Q",
            "routing" => "Routing",
            "logic" => "Logic",
            "setup" => "Setup",
            "hold" => "Hold",
            "source" => "Input",
            "sink" => "Sink",
            other => other,
        }
    }

    /// First location in user (non-library) source, if any.
    pub fn user_source(&self) -> Option<&SourceLoc> {
        self.defined_in.iter().find(|l| !l.is_library())
    }
}

/// One "Critical path report for ..." block.
#[derive(Clone, Debug, Default)]
pub struct CritPathReport {
    /// Launch clock / domain as printed (`clk$SB_IO_IN_$glb_clk`, `<async>`, `posedge clk`).
    pub from: String,
    pub to: String,
    /// True for "Critical path report for clock '...'" (register-to-register in one domain).
    pub clock_to_clock: bool,
    pub hops: Vec<TimingHop>,
    pub logic_ns: f64,
    pub route_ns: f64,
}

impl CritPathReport {
    pub fn total_ns(&self) -> f64 {
        let s = self.logic_ns + self.route_ns;
        if s > 0.0 {
            s
        } else {
            self.hops.last().map(|h| h.total_ns).unwrap_or(0.0)
        }
    }

    /// Short human title, e.g. `clk → clk`, `Inputs → clk`, `clk → Outputs`.
    pub fn title(&self) -> String {
        let a = pretty_domain(&self.from, true);
        let b = pretty_domain(&self.to, false);
        format!("{a} → {b}")
    }

    fn key(&self) -> (String, String, bool) {
        (self.from.clone(), self.to.clone(), self.clock_to_clock)
    }

    pub fn logic_levels(&self) -> usize {
        self.hops.iter().filter(|h| h.kind_tag == "logic").count()
    }
}

/// Final Fmax result for one clock.
#[derive(Clone, Debug, PartialEq)]
pub struct ClockTiming {
    pub name: String,
    pub fmax_mhz: f64,
    pub target_mhz: f64,
    pub pass: bool,
}

impl ClockTiming {
    /// Setup slack of the worst path in this domain: target period − achieved period.
    pub fn slack_ns(&self) -> f64 {
        if self.target_mhz > 0.0 && self.fmax_mhz > 0.0 {
            1000.0 / self.target_mhz - 1000.0 / self.fmax_mhz
        } else {
            0.0
        }
    }

    pub fn display_name(&self) -> String {
        pretty_domain(&self.name, true)
    }
}

/// "Max delay <from> -> <to>: X ns" (paths not constrained by a clock period).
#[derive(Clone, Debug, PartialEq)]
pub struct IoDelay {
    pub from: String,
    pub to: String,
    pub delay_ns: f64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct SlackBin {
    pub lo_ps: i64,
    pub hi_ps: i64,
    /// Endpoint count (approximate: nextpnr prints `*` per N endpoints and `+` for a remainder).
    pub count: u32,
}

/// Everything the timing view extracts from a nextpnr log.
#[derive(Clone, Debug, Default)]
pub struct TimingLog {
    pub clocks: Vec<ClockTiming>,
    pub reports: Vec<CritPathReport>,
    pub io_delays: Vec<IoDelay>,
    /// The last (post-route) slack histogram in the log.
    pub slack_bins: Vec<SlackBin>,
}

impl TimingLog {
    /// Report shown by default: the clock-to-clock path of the worst clock, else the longest.
    pub fn default_report_index(&self) -> Option<usize> {
        if self.reports.is_empty() {
            return None;
        }
        let worst_clock = self
            .clocks
            .iter()
            .min_by(|a, b| a.slack_ns().total_cmp(&b.slack_ns()))
            .map(|c| c.name.clone());
        if let Some(wc) = worst_clock {
            if let Some(i) = self.reports.iter().position(|r| r.clock_to_clock && r.from == wc) {
                return Some(i);
            }
        }
        if let Some(i) = self.reports.iter().position(|r| r.clock_to_clock) {
            return Some(i);
        }
        self.reports
            .iter()
            .enumerate()
            .max_by(|a, b| a.1.total_ns().total_cmp(&b.1.total_ns()))
            .map(|(i, _)| i)
    }

    /// The clock with the least slack.
    pub fn worst_clock(&self) -> Option<&ClockTiming> {
        self.clocks.iter().min_by(|a, b| a.slack_ns().total_cmp(&b.slack_ns()))
    }
}

/// Strip the `Info:` / `Warning:` / `ERROR:` prefix nextpnr puts on each line.
fn strip_log_prefix(line: &str) -> &str {
    let t = line.trim_start();
    for p in ["Info:", "Warning:", "WARNING:", "ERROR:", "Error:"] {
        if let Some(r) = t.strip_prefix(p) {
            return r;
        }
    }
    t
}

fn quoted_parts(s: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut rest = s;
    while let Some(a) = rest.find('\'') {
        let after = &rest[a + 1..];
        let Some(b) = after.find('\'') else { break };
        out.push(&after[..b]);
        rest = &after[b + 1..];
    }
    out
}

/// Parse a nextpnr log. Handles the current format (`type curr total name` tables with
/// `Source`/`Net`/`Sink` rows and "Defined in:" blocks, each report ending with
/// "X ns logic, Y ns routing") and the older `curr total` / `0.4 ns 0.4 ns` formats.
/// Later occurrences (post-route) replace earlier ones (post-place).
pub fn parse_timing_log(text: &str) -> TimingLog {
    let mut log = TimingLog::default();
    let mut cur: Option<CritPathReport> = None;
    let mut in_defined = false;
    let mut in_hist = false;
    let mut hist_unit: u32 = 1;
    let mut hist: Vec<SlackBin> = Vec::new();

    fn finish(log: &mut TimingLog, mut r: CritPathReport) {
        if r.logic_ns == 0.0 && r.route_ns == 0.0 {
            for h in &r.hops {
                if h.is_net {
                    r.route_ns += h.delta_ns;
                } else {
                    r.logic_ns += h.delta_ns;
                }
            }
        }
        if let Some(slot) = log.reports.iter_mut().find(|x| x.key() == r.key()) {
            *slot = r;
        } else {
            log.reports.push(r);
        }
    }

    for raw in text.lines() {
        let rest = strip_log_prefix(raw);
        let t = rest.trim();

        // ---- slack histogram ------------------------------------------------------------
        if t.starts_with("Slack histogram") {
            in_hist = true;
            hist_unit = 1;
            hist = Vec::new();
            continue;
        }
        if in_hist {
            if t.starts_with("legend") || t.starts_with("+ represents") {
                continue;
            }
            if let Some(r) = t.strip_prefix("* represents") {
                hist_unit = r.split_whitespace().next().and_then(|n| n.parse().ok()).unwrap_or(1).max(1);
                continue;
            }
            if let Some(mut bin) = parse_slack_bin(t) {
                let stars = t.rsplit('|').next().unwrap_or("");
                let n_star = stars.chars().filter(|&c| c == '*').count() as u32;
                let plus = stars.contains('+');
                bin.count = n_star * hist_unit + if plus { (hist_unit / 2).max(1) } else { 0 };
                hist.push(bin);
                continue;
            }
            in_hist = false;
            if !hist.is_empty() {
                log.slack_bins = std::mem::take(&mut hist);
            }
        }

        // ---- per-clock Fmax ---------------------------------------------------------------
        if let Some(p) = t.find("Max frequency for clock") {
            let s = &t[p..];
            let q = quoted_parts(s);
            if let Some(name) = q.first() {
                let after = s.rsplit_once("':").map(|x| x.1).unwrap_or("");
                let mut toks = after.split_whitespace();
                let fmax = toks.next().and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0);
                let pass = after.contains("PASS");
                let target = after
                    .split(" at ")
                    .nth(1)
                    .and_then(|x| x.split_whitespace().next())
                    .and_then(|v| v.parse::<f64>().ok())
                    .unwrap_or(0.0);
                let c = ClockTiming {
                    name: name.to_string(),
                    fmax_mhz: fmax,
                    target_mhz: target,
                    pass,
                };
                if let Some(slot) = log.clocks.iter_mut().find(|x| x.name == c.name) {
                    *slot = c;
                } else {
                    log.clocks.push(c);
                }
            }
            continue;
        }

        // ---- unconstrained delays ---------------------------------------------------------
        if let Some(r) = t.strip_prefix("Max delay ") {
            if let (Some((path, val)), true) = (r.rsplit_once(':'), r.contains("->")) {
                if let Some((a, b)) = path.split_once("->") {
                    let d = val.split_whitespace().next().and_then(|v| v.parse::<f64>().ok());
                    if let Some(delay_ns) = d {
                        let e = IoDelay {
                            from: a.trim().to_string(),
                            to: b.trim().to_string(),
                            delay_ns,
                        };
                        if let Some(slot) = log.io_delays.iter_mut().find(|x| x.from == e.from && x.to == e.to) {
                            *slot = e;
                        } else {
                            log.io_delays.push(e);
                        }
                    }
                }
            }
            continue;
        }

        // ---- critical path reports --------------------------------------------------------
        if let Some(p) = t.find("Critical path report for") {
            if let Some(r) = cur.take() {
                finish(&mut log, r);
            }
            let s = &t[p..];
            let q = quoted_parts(s);
            let rep = if s.contains("for clock") {
                let c = q.first().map(|s| s.to_string()).unwrap_or_default();
                CritPathReport {
                    from: c.clone(),
                    to: c,
                    clock_to_clock: true,
                    ..Default::default()
                }
            } else {
                CritPathReport {
                    from: q.first().map(|s| s.to_string()).unwrap_or_default(),
                    to: q.get(1).map(|s| s.to_string()).unwrap_or_default(),
                    clock_to_clock: false,
                    ..Default::default()
                }
            };
            cur = Some(rep);
            in_defined = false;
            continue;
        }
        let Some(rep) = cur.as_mut() else { continue };

        if t.contains("ns logic") && t.contains("routing") {
            if let Some((lg, rt)) = parse_logic_route_summary(t) {
                rep.logic_ns = lg;
                rep.route_ns = rt;
            }
            if let Some(r) = cur.take() {
                finish(&mut log, r);
            }
            in_defined = false;
            continue;
        }
        if t.is_empty() {
            // A blank line ends a report in logs that lack the summary line.
            if let Some(r) = cur.take() {
                finish(&mut log, r);
            }
            in_defined = false;
            continue;
        }
        if t.starts_with("type curr") || t == "curr total" || t.starts_with("curr total") {
            continue;
        }
        if t.starts_with("Defined in") {
            in_defined = true;
            continue;
        }
        if let Some(sink) = t.strip_prefix("Sink ") {
            if let Some(h) = rep.hops.last_mut() {
                h.sink = sink.split_whitespace().next().unwrap_or("").to_string();
            }
            in_defined = false;
            continue;
        }
        if let Some(hop) = parse_crit_hop(t) {
            rep.hops.push(hop);
            in_defined = false;
            continue;
        }
        if in_defined {
            if let Some(h) = rep.hops.last_mut() {
                for part in t.split('|') {
                    if let Some(loc) = parse_source_loc(part.trim()) {
                        if !h.defined_in.contains(&loc) {
                            h.defined_in.push(loc);
                        }
                    }
                }
            }
        }
    }
    if let Some(r) = cur.take() {
        finish(&mut log, r);
    }
    if in_hist && !hist.is_empty() {
        log.slack_bins = hist;
    }
    log
}

/// `src/crc8.v:11.13-11.16` → (`src/crc8.v`, 11). Handles Windows drive letters.
fn parse_source_loc(s: &str) -> Option<SourceLoc> {
    let (file, pos) = s.rsplit_once(':')?;
    let digits: String = pos.chars().take_while(|c| c.is_ascii_digit()).collect();
    let line = digits.parse::<usize>().ok()?;
    if file.is_empty() || line == 0 {
        return None;
    }
    Some(SourceLoc {
        file: file.trim().to_string(),
        line,
    })
}

fn parse_logic_route_summary(line: &str) -> Option<(f64, f64)> {
    // "1.65 ns logic, 3.08 ns routing"
    let toks: Vec<&str> = line.split_whitespace().collect();
    let mut logic = None;
    let mut route = None;
    for i in 1..toks.len().saturating_sub(1) {
        if toks[i] == "ns" {
            let v = toks[i - 1].parse::<f64>().ok();
            let what = toks[i + 1].trim_end_matches(',');
            match what {
                "logic" => logic = v,
                "routing" => route = v,
                _ => {}
            }
        }
    }
    Some((logic?, route?))
}

fn parse_xy(s: &str) -> Option<(i32, i32)> {
    let s = s.trim().strip_prefix('(')?.strip_suffix(')')?;
    let (a, b) = s.split_once(',')?;
    Some((a.trim().parse().ok()?, b.trim().parse().ok()?))
}

fn parse_crit_hop(t: &str) -> Option<TimingHop> {
    // Current:  "clk-to-q  0.54  0.54 Source crc[1]_..._LC.O"
    //           "routing  1.22  1.76 Net crc[1][15] (2,4) -> (7,4)"
    // Older:    "0.54  0.54  Source foo.O"   /   "0.4 ns  0.4 ns  Net bar budget 41.0 ns (1,1) -> (1,2)"
    let toks: Vec<&str> = t.split_whitespace().collect();
    let mut i = 0;
    let mut type_word: Option<&str> = None;
    if toks.first()?.parse::<f64>().is_err() {
        type_word = Some(toks[0]);
        i = 1;
    }
    let delta = toks.get(i)?.parse::<f64>().ok()?;
    i += 1;
    if toks.get(i) == Some(&"ns") {
        i += 1;
    }
    let total = toks.get(i)?.parse::<f64>().ok()?;
    i += 1;
    if toks.get(i) == Some(&"ns") {
        i += 1;
    }
    let tag = *toks.get(i)?;
    if !matches!(tag, "Source" | "Net" | "Logic" | "Sink" | "Routed" | "Setup" | "Hold" | "Clock") {
        return None;
    }
    let body = &toks[i + 1..];
    let element = body.first().map(|s| s.to_string()).unwrap_or_default();
    let is_net = matches!(tag, "Net" | "Routed") || type_word == Some("routing");
    let kind_tag = match type_word {
        Some(w) => w.to_ascii_lowercase(),
        None => match tag {
            "Net" | "Routed" => "routing".into(),
            "Setup" => "setup".into(),
            "Hold" => "hold".into(),
            _ => "logic".into(),
        },
    };
    let mut from_xy = None;
    let mut to_xy = None;
    if is_net {
        if let Some(ai) = body.iter().position(|s| *s == "->") {
            if ai > 0 {
                from_xy = parse_xy(body[ai - 1]);
            }
            to_xy = body.get(ai + 1).and_then(|s| parse_xy(s));
        }
    }
    Some(TimingHop {
        delta_ns: delta,
        total_ns: total,
        is_net,
        kind_tag,
        detail: body.join(" "),
        element,
        sink: String::new(),
        from_xy,
        to_xy,
        defined_in: Vec::new(),
    })
}

fn parse_slack_bin(t: &str) -> Option<SlackBin> {
    // "[  4926,   5134) |*+"
    let lb = t.find('[')?;
    let rp = lb + t.get(lb..)?.find(')')?;
    t.get(rp..)?.find('|')?;
    let (a, b) = t.get(lb + 1..rp)?.split_once(',')?;
    Some(SlackBin {
        lo_ps: a.trim().parse::<i64>().ok()?,
        hi_ps: b.trim().parse::<i64>().ok()?,
        count: 0,
    })
}

/// `clk$SB_IO_IN_$glb_clk` → `clk`, `posedge clk` → `clk`, `<async>` → Inputs/Outputs.
fn pretty_domain(s: &str, is_from: bool) -> String {
    let s = s.trim();
    let s = s
        .strip_prefix("posedge ")
        .or_else(|| s.strip_prefix("negedge "))
        .unwrap_or(s)
        .trim();
    if s == "<async>" || s.is_empty() {
        return if is_from { "Inputs".into() } else { "Outputs".into() };
    }
    match s.split('$').next() {
        Some(base) if !base.is_empty() => base.to_string(),
        _ => s.to_string(),
    }
}

/// Name for chip-planner cross-probing: strip the trailing `.PORT` pin of a cell pin.
fn chip_probe_token(element: &str, is_net: bool) -> String {
    let e = element.trim_matches(|c: char| c == '\'' || c == '"');
    if is_net {
        return e.to_string();
    }
    match e.rsplit_once('.') {
        Some((cell, port)) if !port.is_empty() && port.len() <= 12 && port.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') => {
            cell.to_string()
        }
        _ => e.to_string(),
    }
}

/// Best-effort HDL identifier for "find in source": `dout_SB_DFF_Q_D_..._LC.O` → `dout`,
/// `crc[1][15]` → `crc`, `u_core.state_q[2]` → `state_q`.
fn code_symbol(element: &str, is_net: bool) -> String {
    let base = chip_probe_token(element, is_net);
    let base = base.trim_start_matches('\\').trim_start_matches('$');
    let leaf = base.rsplit('.').next().unwrap_or(base);
    let mut end = leaf.len();
    for pat in ["[", "$", "_SB_", "_TRELLIS", "_LUT4", "_DFF", "_CCU2", "_LC", "_PFUMX", "_L6MUX"] {
        if let Some(p) = leaf.find(pat) {
            end = end.min(p);
        }
    }
    let sym = &leaf[..end];
    if sym.is_empty() {
        leaf.to_string()
    } else {
        sym.to_string()
    }
}

// =============================================================================================
// Netlist summary
// =============================================================================================

/// Pick the top module: the one with a non-zero `top` attribute (set by yosys), else the one
/// not instantiated by any other module, else the first.
pub fn find_top_module(mods: &serde_json::Map<String, Value>) -> Option<String> {
    let attr_true = |v: &Value| -> bool {
        match v {
            Value::Number(n) => n.as_u64().unwrap_or(0) != 0,
            Value::String(s) => {
                let s = s.trim();
                if !s.is_empty() && s.chars().all(|c| c == '0' || c == '1') {
                    s.contains('1')
                } else {
                    s.parse::<i64>().map(|x| x != 0).unwrap_or(false)
                }
            }
            Value::Bool(b) => *b,
            _ => false,
        }
    };
    for (name, m) in mods {
        if let Some(v) = m.get("attributes").and_then(|a| a.get("top")) {
            if attr_true(v) {
                return Some(name.clone());
            }
        }
    }
    let mut used = std::collections::HashSet::new();
    for m in mods.values() {
        if let Some(cells) = m.get("cells").and_then(|c| c.as_object()) {
            for c in cells.values() {
                if let Some(t) = c.get("type").and_then(|t| t.as_str()) {
                    used.insert(t.to_string());
                }
            }
        }
    }
    mods.iter()
        .find(|(n, m)| {
            !used.contains(*n)
                && m.get("attributes")
                    .and_then(|a| a.get("blackbox"))
                    .map(|v| !attr_true(v))
                    .unwrap_or(true)
        })
        .map(|(n, _)| n.clone())
        .or_else(|| mods.keys().next().cloned())
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct NetlistSummary {
    pub top_name: String,
    pub in_ports: Vec<(String, usize)>,
    pub out_ports: Vec<(String, usize)>,
    pub inout_ports: Vec<(String, usize)>,
    pub cell_type_counts: BTreeMap<String, usize>,
    pub kind_counts: [usize; 7],
    pub total_cells: usize,
    pub total_nets: usize,
}

impl NetlistSummary {
    fn with_ports(top: &str, ports: Option<&serde_json::Map<String, Value>>) -> Self {
        let mut s = Self { top_name: top.trim_start_matches('\\').to_string(), ..Default::default() };
        if let Some(ports) = ports {
            for (pn, po) in ports {
                let dir = po.get("direction").and_then(|d| d.as_str()).unwrap_or("");
                let w = po.get("bits").and_then(|b| b.as_array()).map(|a| a.len()).unwrap_or(1);
                match dir {
                    "input" => s.in_ports.push((pn.clone(), w)),
                    "output" => s.out_ports.push((pn.clone(), w)),
                    _ => s.inout_ports.push((pn.clone(), w)),
                }
            }
            // Clocks first, then alphabetical.
            let key = |p: &(String, usize)| (!is_clock_name(&p.0), p.0.to_ascii_lowercase());
            s.in_ports.sort_by_key(key);
            s.out_ports.sort_by_key(key);
            s.inout_ports.sort_by_key(key);
        }
        s
    }

    fn count_cell(&mut self, kind: &str, params: Option<&serde_json::Map<String, Value>>) {
        self.total_cells += 1;
        *self.cell_type_counts.entry(kind.to_owned()).or_default() += 1;
        self.kind_counts[kind_index(CellKind::classify(kind, params))] += 1;
    }
}

// A routed design normally has one flat module. Skip placement attributes,
// routing strings and cell connections instead of building a second chip model.
// Keep the general reader for hierarchical designs and alternative JSON layouts.
fn summarize_flat(data: &[u8]) -> Option<NetlistSummary> {
    #[derive(serde::Deserialize)]
    struct Design {
        modules: BTreeMap<String, Module>,
    }
    #[derive(serde::Deserialize)]
    struct Module {
        ports: serde_json::Map<String, Value>,
        cells: BTreeMap<String, Cell>,
        netnames: BTreeMap<String, Net>,
    }
    #[derive(serde::Deserialize)]
    struct Cell {
        #[serde(rename = "type")]
        kind: String,
        parameters: Option<serde_json::Map<String, Value>>,
    }
    #[derive(serde::Deserialize)]
    struct Net {
        hide_name: Option<u64>,
    }

    let design: Design = serde_json::from_slice(data).ok()?;
    if design.modules.len() != 1 {
        return None;
    }
    let (name, module) = design.modules.into_iter().next()?;
    let mut summary = NetlistSummary::with_ports(&name, Some(&module.ports));
    for cell in module.cells.values() {
        summary.count_cell(&cell.kind, cell.parameters.as_ref());
    }
    summary.total_nets = module.netnames.values().filter(|net| net.hide_name != Some(1)).count();
    Some(summary)
}

fn read_summary(data: &[u8]) -> Option<NetlistSummary> {
    summarize_flat(data).or_else(|| serde_json::from_slice(data).ok().map(|v| parse_netlist_summary(&v)))
}

pub fn parse_netlist_summary(v: &Value) -> NetlistSummary {
    let Some(mods) = v.get("modules").and_then(Value::as_object) else { return NetlistSummary::default() };
    let Some(top) = find_top_module(mods) else { return NetlistSummary::default() };
    let mobj = &mods[&top];
    let mut s = NetlistSummary::with_ports(&top, mobj.get("ports").and_then(Value::as_object));
    if let Some(cells) = mobj.get("cells").and_then(Value::as_object) {
        for cell in cells.values() {
            let kind = cell.get("type").and_then(Value::as_str).unwrap_or("UNKNOWN");
            s.count_cell(kind, cell.get("parameters").and_then(Value::as_object));
        }
    }
    if let Some(nets) = mobj.get("netnames").and_then(Value::as_object) {
        s.total_nets = nets.values().filter(|n| !is_hidden_net(n)).count();
    }
    s
}

fn is_hidden_net(n: &Value) -> bool {
    n.get("hide_name").and_then(|h| h.as_u64()).unwrap_or(0) == 1
}

fn is_clock_name(n: &str) -> bool {
    let l = n.to_ascii_lowercase();
    l == "clk" || l.starts_with("clk") || l.ends_with("clk") || l.contains("clock")
}

const KINDS: [CellKind; 7] = [
    CellKind::Io,
    CellKind::Logic,
    CellKind::Ff,
    CellKind::Bram,
    CellKind::Dsp,
    CellKind::Clock,
    CellKind::Other,
];

fn kind_index(k: CellKind) -> usize {
    KINDS.iter().position(|x| *x == k).unwrap_or(6)
}

fn kind_color(k: CellKind) -> Color32 {
    let p = pal();
    match k {
        CellKind::Io => p.cat_io,
        CellKind::Logic => p.cat_logic,
        CellKind::Ff => p.cat_ff,
        CellKind::Bram => p.cat_bram,
        CellKind::Dsp => p.cat_dsp,
        CellKind::Clock => p.cat_clock,
        CellKind::Other => p.cat_other,
    }
}

fn kind_name(k: CellKind) -> &'static str {
    match k {
        CellKind::Io => "I/O",
        CellKind::Logic => "Logic",
        CellKind::Ff => "Registers",
        CellKind::Bram => "Block RAM",
        CellKind::Dsp => "DSP",
        CellKind::Clock => "Clocking",
        CellKind::Other => "Other",
    }
}

// =============================================================================================
// View
// =============================================================================================

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum AnalysisSubTab {
    Timing,
    Schematic,
}

/// The sign-off path can differ from every path in the placer log. Never
/// infer its endpoints or depth from a nextpnr report.
#[derive(Debug)]
struct IceTimePath {
    mhz: f64,
    delay_ns: f64,
    levels: usize,
    endpoints: Option<String>,
    report: String,
}

impl IceTimePath {
    fn parse(report: String) -> Option<Self> {
        let field = |key| report.lines().find_map(|s| s.trim().strip_prefix(key)).map(str::trim);
        let levels = field("Total number of logic levels:")?.parse().ok()?;
        let (ns, freq) = field("Total path delay:")?.split_once(" ns (")?;
        let delay_ns = ns.parse::<f64>().ok()?;
        let mhz = freq.strip_suffix(" MHz)")?.parse::<f64>().ok()?;
        if !mhz.is_finite() || mhz <= 0.0 || !delay_ns.is_finite() || delay_ns <= 0.0 {
            return None;
        }
        // icetime lists named nets as time ranges, then the destination pin.
        // If names are unavailable the full report is still useful.
        let endpoints = report.split_once("Resolvable net names on path:").and_then(|(_, names)| {
            let mut lines = names.trim().lines().map(str::trim).take_while(|s| !s.is_empty());
            let (_, first) = lines.next()?.split_once(" ns ..")?;
            let (_, start) = first.split_once(" ns ")?;
            let (_, end) = lines.find_map(|line| line.split_once(" -> "))?;
            let end = end.strip_suffix("$SB_IO_OUT").unwrap_or(end);
            Some(format!("{} → {end}", start.trim()))
        });
        Some(Self { mhz, delay_ns, levels, endpoints, report })
    }
}

/// File signature used to detect a rebuild into the same output directory.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct LoadSig {
    dir: PathBuf,
    log: Option<SystemTime>,
    timer: Option<SystemTime>,
    pnr: Option<SystemTime>,
    synth: Option<SystemTime>,
}

impl LoadSig {
    fn of(dir: &Path) -> Self {
        let mt = |n: &str| fs::metadata(dir.join(n)).and_then(|m| m.modified()).ok();
        Self {
            dir: dir.to_path_buf(),
            log: mt("best.log"),
            timer: mt("timing.txt"),
            pnr: mt("post_pnr.json"),
            synth: mt("synth.json"),
        }
    }
}

pub struct AnalysisView {
    pub sub_tab: Option<AnalysisSubTab>,
    reset_timing_scroll: bool,
    pub loaded_dir: Option<String>,
    /// Launch clock of the selected critical path.
    pub clock_name: String,
    /// Logic / routing / total delay of the selected critical path.
    pub logic_ns: f64,
    pub route_ns: f64,
    pub total_ns: f64,
    /// Stages of the selected critical path.
    pub hops: Vec<TimingHop>,
    pub slack_bins: Vec<SlackBin>,
    /// Full parsed timing log.
    pub timing: TimingLog,
    /// Index into `timing.reports` of the path shown.
    pub selected_report: usize,
    pub has_log: bool,
    signoff_path: Option<IceTimePath>,

    // Netlist summary
    pub top_name: String,
    pub in_ports: Vec<(String, usize)>,
    pub out_ports: Vec<(String, usize)>,
    pub inout_ports: Vec<(String, usize)>,
    pub cell_type_counts: BTreeMap<String, usize>,
    pub kind_counts: [usize; 7],
    pub total_cells: usize,
    pub total_nets: usize,
    pub selected_block: Option<CellKind>,
    pub schem_zoom: f32,
    pub schem_pan: Vec2,

    sig: Option<LoadSig>,
    last_check: Option<Instant>,
    netlist_file: String,
    help_requested: bool,
}

impl Default for AnalysisView {
    fn default() -> Self {
        Self::new()
    }
}

impl AnalysisView {
    pub fn new() -> Self {
        Self {
            sub_tab: Some(AnalysisSubTab::Timing),
            reset_timing_scroll: true,
            loaded_dir: None,
            clock_name: String::new(),
            logic_ns: 0.0,
            route_ns: 0.0,
            total_ns: 0.0,
            hops: Vec::new(),
            slack_bins: Vec::new(),
            timing: TimingLog::default(),
            selected_report: 0,
            has_log: false,
            signoff_path: None,
            top_name: String::new(),
            in_ports: Vec::new(),
            out_ports: Vec::new(),
            inout_ports: Vec::new(),
            cell_type_counts: BTreeMap::new(),
            kind_counts: [0; 7],
            total_cells: 0,
            total_nets: 0,
            selected_block: None,
            schem_zoom: 1.0,
            schem_pan: Vec2::ZERO,
            sig: None,
            last_check: None,
            netlist_file: String::new(),
            help_requested: false,
        }
    }

    pub fn take_help_request(&mut self) -> bool {
        std::mem::take(&mut self.help_requested)
    }

    /// A direct timing link should show the result, even if the last visit
    /// ended on Netlist or deep in the path table.
    pub fn focus_timing_summary(&mut self) {
        self.sub_tab = Some(AnalysisSubTab::Timing);
        self.reset_timing_scroll = true;
    }

    /// Load both reports for callers that need the complete analysis.
    pub fn load_from_build(&mut self, out_dir: &Path) {
        self.load_timing(out_dir);
        self.ensure_netlist(out_dir);
    }

    /// Check for changes once a second. Opening Timing only needs the logs,
    /// so defer the much larger netlist until its tab is actually selected.
    fn load_timing(&mut self, out_dir: &Path) {
        let same_dir = self.sig.as_ref().map(|s| s.dir == out_dir).unwrap_or(false);
        if same_dir {
            if let Some(t) = self.last_check {
                if t.elapsed().as_millis() < 1000 {
                    return;
                }
            }
        }
        self.last_check = Some(Instant::now());
        let sig = LoadSig::of(out_dir);
        if self.sig.as_ref() == Some(&sig) {
            return;
        }
        if !same_dir {
            self.reset_timing_scroll = true;
            self.selected_block = None;
            self.schem_pan = Vec2::ZERO;
            self.schem_zoom = 1.0;
        }
        if !same_dir || self.sig.as_ref().is_some_and(|old| old.pnr != sig.pnr || old.synth != sig.synth) {
            self.netlist_file.clear();
            self.set_summary(NetlistSummary::default());
        }
        self.sig = Some(sig);
        self.reload_timing(out_dir);
    }

    /// Force a re-read of the current build directory.
    pub fn reload(&mut self) {
        if let Some(s) = self.sig.take() {
            self.last_check = None;
            let had_netlist = !self.netlist_file.is_empty();
            self.load_timing(&s.dir);
            if had_netlist {
                self.ensure_netlist(&s.dir);
            }
        }
    }

    fn reload_timing(&mut self, out_dir: &Path) {
        self.loaded_dir = Some(out_dir.display().to_string());
        self.signoff_path = fs::read_to_string(out_dir.join("timing.txt")).ok().and_then(IceTimePath::parse);
        match fs::read_to_string(out_dir.join("best.log")) {
            Ok(text) => {
                self.timing = parse_timing_log(&text);
                self.has_log = true;
            }
            Err(_) => {
                self.timing = TimingLog::default();
                self.has_log = false;
            }
        }
        self.slack_bins = self.timing.slack_bins.clone();
        let idx = self.timing.default_report_index().unwrap_or(0);
        self.select_report(idx);
    }

    fn ensure_netlist(&mut self, out_dir: &Path) {
        if !self.netlist_file.is_empty() {
            return;
        }
        let json_path = if out_dir.join("post_pnr.json").is_file() {
            self.netlist_file = "post_pnr.json".into();
            out_dir.join("post_pnr.json")
        } else {
            self.netlist_file = "synth.json".into();
            out_dir.join("synth.json")
        };
        let summary = fs::read(&json_path).ok().and_then(|data| read_summary(&data)).unwrap_or_default();
        self.set_summary(summary);
        if let Some(k) = self.selected_block {
            if self.kind_counts[kind_index(k)] == 0 {
                self.selected_block = None;
            }
        }
    }

    fn set_summary(&mut self, summary: NetlistSummary) {
        self.top_name = summary.top_name;
        self.in_ports = summary.in_ports;
        self.out_ports = summary.out_ports;
        self.inout_ports = summary.inout_ports;
        self.cell_type_counts = summary.cell_type_counts;
        self.kind_counts = summary.kind_counts;
        self.total_cells = summary.total_cells;
        self.total_nets = summary.total_nets;
    }

    /// Show critical path report `idx` (index into `timing.reports`).
    pub fn select_report(&mut self, idx: usize) {
        self.selected_report = idx;
        if let Some(r) = self.timing.reports.get(idx) {
            self.clock_name = pretty_domain(&r.from, true);
            self.hops = r.hops.clone();
            self.logic_ns = r.logic_ns;
            self.route_ns = r.route_ns;
            self.total_ns = r.total_ns();
        } else {
            self.clock_name.clear();
            self.hops.clear();
            self.logic_ns = 0.0;
            self.route_ns = 0.0;
            self.total_ns = 0.0;
        }
    }

    pub fn ui(&mut self, ui: &mut egui::Ui, report: Option<&BuildReport>, trigger_build: &mut bool) -> Option<CrossProbeAction> {
        let Some(rep) = report else {
            egui::Frame::none().fill(pal().bg).show(ui, |ui| {
                ui.set_min_size(ui.available_size());
                if theme::empty_state(
                    ui,
                    icon::TIMER,
                    "No timing data yet",
                    "Build the design to see Fmax, slack, the critical path and a netlist summary.",
                    Some((icon::PLAY, "Build design")),
                ) {
                    *trigger_build = true;
                }
            });
            return None;
        };

        self.load_timing(&rep.out_dir);
        let mut tab = self.sub_tab.unwrap_or(AnalysisSubTab::Timing);
        self.toolbar(ui, rep, &mut tab);
        self.sub_tab = Some(tab);

        match tab {
            AnalysisSubTab::Timing => self.ui_timing(ui, rep),
            AnalysisSubTab::Schematic => {
                self.ensure_netlist(&rep.out_dir);
                self.ui_schematic(ui, rep)
            }
        }
    }

    fn toolbar(&mut self, ui: &mut egui::Ui, rep: &BuildReport, tab: &mut AnalysisSubTab) {
        let p = pal();
        let resp = egui::Frame::none()
            .fill(p.panel)
            .inner_margin(egui::Margin::symmetric(10.0, 5.0))
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    ui.spacing_mut().item_spacing.x = 6.0;
                    theme::segmented(ui, tab, &[(AnalysisSubTab::Timing, "Timing"), (AnalysisSubTab::Schematic, "Netlist")]);
                    if *tab == AnalysisSubTab::Timing && self.timing.reports.len() > 1 {
                        ui.add_space(6.0);
                        let compact = ui.available_width() < 390.0;
                        ui.label(theme::muted(if compact { "Path" } else { "nextpnr path" }));
                        let cur = self
                            .timing
                            .reports
                            .get(self.selected_report)
                            .map(|r| r.title())
                            .unwrap_or_default();
                        let mut pick = None;
                        egui::ComboBox::from_id_salt("timing_report_pick")
                            .selected_text(cur)
                            .width(if compact { 124.0 } else { 180.0 })
                            .truncate()
                            .show_ui(ui, |ui| {
                                for (i, r) in self.timing.reports.iter().enumerate() {
                                    let label = format!("{}   {:.2} ns", r.title(), r.total_ns());
                                    if ui.selectable_label(i == self.selected_report, label).clicked() {
                                        pick = Some(i);
                                    }
                                }
                            });
                        if let Some(i) = pick {
                            self.select_report(i);
                        }
                    }
                    if *tab == AnalysisSubTab::Schematic && theme::icon_button(ui, icon::CORNERS_OUT, "Fit to view").clicked() {
                        self.schem_zoom = 1.0;
                        self.schem_pan = Vec2::ZERO;
                    }
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, icon::QUESTION, "Open Timing chapter in handbook").clicked() {
                            self.help_requested = true;
                        }
                        if theme::icon_button(ui, icon::ARROWS_CLOCKWISE, "Reload build results").clicked() {
                            self.reload();
                        }
                        if *tab == AnalysisSubTab::Timing
                            && !self.hops.is_empty()
                            && theme::icon_button(ui, icon::COPY, "Copy selected nextpnr path").clicked()
                        {
                            ui.ctx().copy_text(self.path_as_text());
                        }
                        let dev = if rep.part.is_empty() { rep.device.clone() } else { rep.part.clone() };
                        if !dev.is_empty() && ui.available_width() > 70.0 {
                            ui.add(egui::Label::new(theme::faint(&dev)).truncate()).on_hover_text(dev);
                        }
                    });
                });
            });
        let r = resp.response.rect;
        ui.painter().hline(r.x_range(), r.bottom(), theme::stroke(1.0, p.divider));
    }

    fn path_as_text(&self) -> String {
        let mut s = String::new();
        if let Some(r) = self.timing.reports.get(self.selected_report) {
            s.push_str(&format!("nextpnr critical path {}  ·  {:.2} ns ({:.2} ns logic, {:.2} ns routing)\n", r.title(), r.total_ns(), r.logic_ns, r.route_ns));
        }
        s.push_str(&format!("{:<12} {:>8} {:>8}  {}\n", "Type", "Incr", "Total", "Element"));
        for h in &self.hops {
            s.push_str(&format!("{:<12} {:>8.2} {:>8.2}  {}\n", h.kind_label(), h.delta_ns, h.total_ns, h.detail));
            if !h.sink.is_empty() {
                s.push_str(&format!("{:<12} {:>8} {:>8}    sink {}\n", "", "", "", h.sink));
            }
        }
        s
    }

    // ---------------------------------------------------------------------------------------
    // Timing tab
    // ---------------------------------------------------------------------------------------

    fn ui_timing(&mut self, ui: &mut egui::Ui, rep: &BuildReport) -> Option<CrossProbeAction> {
        let mut action = None;
        let p = pal();
        egui::Frame::none().fill(p.bg).inner_margin(egui::Margin::symmetric(16.0, 14.0)).show(ui, |ui| {
            ui.set_min_size(ui.available_size());
            if !self.has_log && rep.fmax <= 0.0 {
                theme::empty_state(
                    ui,
                    icon::TIMER,
                    "No timing report",
                    "This build has no place-and-route log. Run a full build to analyse timing.",
                    None,
                );
                return;
            }
            let mut scroll = egui::ScrollArea::vertical().id_salt("timing_main_scroll").auto_shrink([false, false]);
            if std::mem::take(&mut self.reset_timing_scroll) {
                scroll = scroll.vertical_scroll_offset(0.0);
            }
            scroll.show(ui, |ui| {
                self.summary_row(ui, rep);
                ui.add_space(12.0);
                self.clocks_card(ui, rep);
                ui.add_space(12.0);
                action = self.path_card(ui);
                ui.add_space(12.0);
                self.histogram_card(ui);
                ui.add_space(8.0);
            });
        });
        action
    }

    fn separate_signoff(&self, rep: &BuildReport) -> bool {
        rep.fmax > 0.0 && !rep.timing_source.is_empty() && !rep.timing_source.starts_with("nextpnr")
    }

    fn icetime_path(&self, rep: &BuildReport) -> Option<&IceTimePath> {
        // A directory may be reused across builds, or contain an old timer
        // report after nextpnr fallback. Only show a matching result.
        if rep.timing_source.split_whitespace().next() != Some("icetime") {
            return None;
        }
        self.signoff_path.as_ref().filter(|path| path.mhz == rep.fmax)
    }

    fn summary_row(&self, ui: &mut egui::Ui, rep: &BuildReport) {
        let p = pal();
        let worst = self.timing.worst_clock();
        let signoff = self.separate_signoff(rep);
        let timer = self.icetime_path(rep);
        let (fmax, target, pass) = match worst {
            Some(c) if !signoff => (c.fmax_mhz, c.target_mhz, Some(c.pass)),
            _ => {
                let verdict = match rep.timing_state.as_str() {
                    "met" => Some(true),
                    "missed" => Some(false),
                    _ => None,
                };
                (rep.fmax, rep.target_mhz, verdict)
            }
        };
        let constrained = target > 0.0 && fmax > 0.0;
        let n_clocks = self.timing.clocks.len();
        ui.horizontal_wrapped(|ui| {
            if rep.timing_state == "hold violation" {
                theme::status_chip(ui, Status::Fail, "Hold violation");
                ui.label(theme::muted("Setup estimates only. Check the hold paths in best.log."));
            } else if let Some(pass) = pass.filter(|_| constrained) {
                let (status, label) = if pass { (Status::Pass, "Timing met") } else { (Status::Fail, "Timing missed") };
                theme::status_chip(ui, status, label);
            }
            if signoff {
                let tool = rep.timing_source.split_whitespace().next().unwrap_or_default();
                ui.label(theme::muted(format!("Final timing from {tool}")));
                if let Some(clock) = worst {
                    let label = if n_clocks > 1 { "Worst nextpnr clock" } else { "nextpnr estimate" };
                    ui.label(theme::small(format!("·  {label}  {:.2} MHz", clock.fmax_mhz)));
                }
            } else if n_clocks > 1 {
                ui.label(theme::muted(format!("Showing the worst of {n_clocks} clocks")));
            }
        });
        let columns = if ui.available_width() >= 740.0 { 4 } else { 2 };
        let height = if timer.is_some() {
            86.0
        } else if ui.available_width() / (columns as f32) < 250.0 {
            110.0
        } else {
            96.0
        };
        for row in 0..4 / columns {
            ui.columns(columns, |cols| {
                for (i, col) in cols.iter_mut().enumerate() {
                    theme::card().show(col, |ui| {
                        ui.set_width(ui.available_width());
                        ui.set_min_height(height);
                        match columns * row + i {
                            0 => {
                                let cap = if target > 0.0 { format!("Target {target:.2} MHz") } else { "No clock constraint".into() };
                                let name = if signoff { "Sign-off Fmax" } else { "Fmax" };
                                if fmax > 0.0 {
                                    theme::metric(ui, name, &format!("{fmax:.2}"), "MHz", &cap, p.text);
                                } else {
                                    theme::metric(ui, name, "—", "", "No clocked path", p.text_muted);
                                }
                            }
                            1 if constrained => {
                                let slack = 1000.0 / target - 1000.0 / fmax;
                                let color = if slack >= 0.0 { p.success } else { p.danger };
                                let cap = format!("Period {:.2} ns of {:.2} ns", 1000.0 / fmax, 1000.0 / target);
                                theme::metric(ui, "Worst slack (setup)", &format!("{slack:+.2}"), "ns", &cap, color);
                            }
                            1 => theme::metric(ui, "Worst slack (setup)", "—", "", "No constrained clock", p.text_muted),
                            2 => self.delay_metric(ui, timer, target),
                            _ => self.levels_metric(ui, timer),
                        }
                    });
                }
            });
        }
        if let Some(path) = timer {
            self.signoff_details(ui, path);
        }
    }

    fn delay_metric(&self, ui: &mut egui::Ui, timer: Option<&IceTimePath>, target: f64) {
        let p = pal();
        if let Some(path) = timer {
            let fraction = path.delay_ns * target / 1000.0;
            let cap = if target > 0.0 {
                format!("{:.1}% of clock period", fraction * 100.0)
            } else {
                "icetime critical path".into()
            };
            theme::metric(ui, "Path delay", &format!("{:.2}", path.delay_ns), "ns", &cap, p.text);
            if target > 0.0 {
                let color = if path.mhz < target { p.danger } else { p.accent };
                theme::bar(ui, fraction as f32, color, ui.available_width(), 5.0);
            }
            return;
        }
        if self.total_ns <= 0.0 {
            theme::metric(ui, "Path delay", "—", "", "No path reported", p.text_muted);
            return;
        }
        theme::metric(ui, "nextpnr path delay", &format!("{:.2}", self.total_ns), "ns", "", p.text);
        let total = self.logic_ns + self.route_ns;
        if total > 0.0 {
            ui.add_space(2.0);
            split_bar(ui, (self.logic_ns / total) as f32);
            ui.add_space(2.0);
            let legend = |ui: &mut egui::Ui, color, label| {
                ui.spacing_mut().item_spacing.x = 4.0;
                theme::dot(ui, color, 3.5);
                ui.label(theme::small(label));
            };
            let logic = format!("Logic {:.2} ns", self.logic_ns);
            let route = format!("Route {:.2} ns", self.route_ns);
            if ui.available_width() < 210.0 {
                ui.spacing_mut().item_spacing.y = 1.0;
                ui.horizontal(|ui| legend(ui, p.cat_logic, logic));
                ui.horizontal(|ui| legend(ui, p.cat_clock, route));
            } else {
                ui.horizontal(|ui| {
                    legend(ui, p.cat_logic, logic);
                    ui.add_space(4.0);
                    legend(ui, p.cat_clock, route);
                });
            }
        }
    }

    fn levels_metric(&self, ui: &mut egui::Ui, timer: Option<&IceTimePath>) {
        if let Some(path) = timer {
            theme::metric(ui, "Logic levels", &path.levels.to_string(), "", "icetime critical path", pal().text);
        } else if let Some(report) = self.timing.reports.get(self.selected_report).filter(|r| !r.hops.is_empty()) {
            let cap = format!("{} stages · {}", report.hops.len(), report.title());
            theme::metric(ui, "nextpnr logic levels", &report.logic_levels().to_string(), "", &cap, pal().text);
        } else {
            theme::metric(ui, "Logic levels", "—", "", "No path reported", pal().text_muted);
        }
    }

    fn signoff_details(&self, ui: &mut egui::Ui, path: &IceTimePath) {
        let id = ui.make_persistent_id(("icetime_report", &self.loaded_dir));
        theme::card().inner_margin(egui::Margin::symmetric(12.0, 7.0)).show(ui, |ui| {
            ui.set_width(ui.available_width());
            let mut state = egui::collapsing_header::CollapsingState::load_with_default_open(ui.ctx(), id, false);
            ui.horizontal(|ui| {
                let caret = if state.is_open() { icon::CARET_DOWN } else { icon::CARET_RIGHT };
                if theme::ghost_button(ui, caret, "icetime report").clicked() {
                    state.toggle(ui);
                }
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if theme::icon_button(ui, icon::COPY, "Copy full icetime report").clicked() {
                        ui.ctx().copy_text(path.report.clone());
                    }
                    if let Some(names) = &path.endpoints {
                        ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                            ui.add(egui::Label::new(theme::mono(names).color(pal().accent)).truncate()).on_hover_text(names);
                        });
                    }
                });
            });
            state.show_body_unindented(ui, |ui| {
                theme::code_frame().show(ui, |ui| {
                    ui.set_width(ui.available_width());
                    egui::ScrollArea::both().auto_shrink([false, true]).max_height(300.0).id_salt("icetime_source").show(ui, |ui| {
                        ui.add(egui::Label::new(theme::mono(path.report.trim())).extend().selectable(true));
                    });
                });
            });
        });
    }

    fn clocks_card(&self, ui: &mut egui::Ui, rep: &BuildReport) {
        let p = pal();
        theme::card_with_header(
            ui,
            if !self.timing.clocks.is_empty() && self.separate_signoff(rep) {
                "Clock estimates from nextpnr"
            } else {
                "Clocks"
            },
            |_| {},
            |ui| {
                let clocks: Vec<ClockTiming> = if self.timing.clocks.is_empty() && rep.fmax > 0.0 {
                    vec![ClockTiming {
                        name: "Design clock".into(),
                        fmax_mhz: rep.fmax,
                        target_mhz: rep.target_mhz,
                        pass: rep.timing_state == "met",
                    }]
                } else {
                    self.timing.clocks.clone()
                };
                if clocks.is_empty() {
                    ui.label(theme::muted("No clocks were analysed in this build."));
                    return;
                }
                let w = ui.available_width();
                let compact = w < 660.0;
                let (cols, headings) = if compact {
                    ([0.22, 0.19, 0.19, 0.17, 0.23], ["Clock", "Fmax MHz", "Target MHz", "Slack ns", "Status"])
                } else {
                    ([0.34, 0.16, 0.16, 0.16, 0.18], ["Clock", "Fmax", "Target", "Slack", "Status"])
                };
                let mhz = if compact { "" } else { " MHz" };
                let ns = if compact { "" } else { " ns" };
                table_header(ui, w, &cols, &headings, &[false, true, true, true, false]);
                for (i, c) in clocks.iter().enumerate() {
                    table_row(ui, w, 30.0, i, |ui, cw| {
                        cell(ui, cw * cols[0], false, |ui| {
                            ui.add(egui::Label::new(theme::mono(c.display_name())).truncate()).on_hover_text(&c.name);
                        });
                        cell(ui, cw * cols[1], true, |ui| {
                            ui.label(theme::mono(format!("{:.2}{mhz}", c.fmax_mhz)));
                        });
                        cell(ui, cw * cols[2], true, |ui| {
                            ui.label(RichText::new(if c.target_mhz > 0.0 { format!("{:.2}{mhz}", c.target_mhz) } else { "—".into() }).monospace().color(p.text_muted));
                        });
                        let constrained = c.target_mhz > 0.0 && c.fmax_mhz > 0.0;
                        let s = c.slack_ns();
                        cell(ui, cw * cols[3], true, |ui| {
                            if constrained {
                                ui.label(RichText::new(format!("{s:+.2}{ns}")).monospace().color(if s >= 0.0 { p.success } else { p.danger }));
                            } else {
                                ui.label(theme::faint("—"));
                            }
                        });
                        cell(ui, cw * cols[4], false, |ui| {
                            ui.add_space(8.0);
                            if !constrained {
                                ui.label(theme::faint("—"));
                            } else if c.pass {
                                theme::status_chip(ui, Status::Pass, "Met");
                            } else {
                                theme::status_chip(ui, Status::Fail, "Missed");
                            }
                        });
                    });
                }
                if !self.timing.io_delays.is_empty() {
                    ui.add_space(10.0);
                    theme::section_label(ui, "Unconstrained I/O paths");
                    ui.add_space(2.0);
                    for (i, d) in self.timing.io_delays.iter().enumerate() {
                        table_row(ui, w, 26.0, i, |ui, cw| {
                            cell(ui, cw * 0.66, false, |ui| {
                                ui.label(theme::mono(format!("{} → {}", pretty_domain(&d.from, true), pretty_domain(&d.to, false))));
                            });
                            cell(ui, cw * 0.32, true, |ui| {
                                ui.label(theme::mono(format!("{:.2} ns", d.delay_ns)));
                            });
                        });
                    }
                }
            },
        );
    }

    fn path_card(&self, ui: &mut egui::Ui) -> Option<CrossProbeAction> {
        let p = pal();
        let mut action = None;
        let header = match self.timing.reports.get(self.selected_report) {
            Some(r) => format!("nextpnr critical path  ·  {}  ·  {:.2} ns", r.title(), r.total_ns()),
            None => "nextpnr critical path".to_string(),
        };
        theme::card_with_header(
            ui,
            &header,
            |_| {},
            |ui| {
                if self.hops.is_empty() {
                    ui.label(theme::muted(if self.has_log {
                        "nextpnr did not report a critical path for this build."
                    } else {
                        "No place-and-route log was found for this build."
                    }));
                    return;
                }
                egui::ScrollArea::horizontal().id_salt("timing_path_table").auto_shrink([false, true]).show(ui, |ui| {
                    let w = ui.available_width().max(530.0);
                    // Type | Incr | Total | Element | Source | actions
                    let fixed = 96.0 + 76.0 + 76.0 + 72.0;
                    let src_w = (w * 0.18).clamp(90.0, (w - fixed - 120.0).min(200.0));
                    let elem_w = (w - fixed - src_w).max(120.0);
                    let widths = [96.0, 76.0, 76.0, elem_w, src_w, 72.0];
                    let fr: Vec<f32> = widths.iter().map(|x| x / w).collect();
                    table_header(ui, w, &fr, &["Type", "Incr (ns)", "Total (ns)", "Element", "Source", ""], &[false, true, true, false, false, false]);
                    for (i, h) in self.hops.iter().enumerate() {
                        let tall = h.is_net && !h.sink.is_empty();
                        let row_h = if tall { 42.0 } else { 30.0 };
                        table_row(ui, w, row_h, i, |ui, _cw| {
                            cell(ui, widths[0], false, |ui| {
                                let c = match h.kind_tag.as_str() {
                                    "routing" => p.cat_clock,
                                    "logic" => p.cat_logic,
                                    "clk-to-q" => p.cat_ff,
                                    "setup" | "hold" => p.warning,
                                    _ => p.cat_io,
                                };
                                theme::tag(ui, h.kind_label(), c);
                            });
                            cell(ui, widths[1], true, |ui| {
                                ui.label(theme::mono(format!("{:.2}", h.delta_ns)));
                            });
                            cell(ui, widths[2], true, |ui| {
                                ui.label(RichText::new(format!("{:.2}", h.total_ns)).monospace().color(p.text_muted));
                            });
                            cell(ui, widths[3], false, |ui| {
                                ui.add_space(8.0);
                                ui.vertical(|ui| {
                                    ui.spacing_mut().item_spacing.y = 1.0;
                                    let mut main = h.element.clone();
                                    if let (Some(a), Some(b)) = (h.from_xy, h.to_xy) {
                                        main = format!("{main}   ({},{}) → ({},{})", a.0, a.1, b.0, b.1);
                                    }
                                    ui.add(egui::Label::new(theme::mono(main)).truncate()).on_hover_text(&h.detail);
                                    if tall {
                                        ui.add(egui::Label::new(RichText::new(format!("to {}", h.sink)).monospace().size(11.0).color(p.text_faint)).truncate())
                                            .on_hover_text(&h.sink);
                                    }
                                });
                            });
                            cell(ui, widths[4], false, |ui| {
                                if let Some(loc) = h.user_source() {
                                    let r = ui
                                        .add(egui::Label::new(RichText::new(format!("{}:{}", loc.file_name(), loc.line)).color(p.accent)).truncate().sense(Sense::click()))
                                        .on_hover_text(format!("Open {}:{}", loc.file, loc.line));
                                    if r.hovered() {
                                        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
                                    }
                                    if r.clicked() {
                                        action = Some(CrossProbeAction::JumpToSource {
                                            file: loc.file.clone(),
                                            line: loc.line,
                                        });
                                    }
                                } else if !h.defined_in.is_empty() {
                                    ui.label(theme::faint("Library cell")).on_hover_text(
                                        h.defined_in.iter().map(|l| format!("{}:{}", l.file, l.line)).collect::<Vec<_>>().join("\n"),
                                    );
                                }
                            });
                            cell(ui, widths[5], false, |ui| {
                                ui.spacing_mut().item_spacing.x = 0.0;
                                ui.spacing_mut().button_padding.x = 5.0;
                                if theme::icon_button(ui, icon::CPU, "Show on chip").clicked() {
                                    action = Some(CrossProbeAction::HighlightChipNet(chip_probe_token(&h.element, h.is_net)));
                                }
                                if theme::icon_button(ui, icon::CODE, "Find in source").clicked() {
                                    action = Some(CrossProbeAction::JumpToCodeSymbol(code_symbol(&h.element, h.is_net)));
                                }
                            });
                        });
                    }
                });
            },
        );
        action
    }

    fn histogram_card(&self, ui: &mut egui::Ui) {
        let p = pal();
        theme::card_with_header(
            ui,
            "nextpnr endpoint slack",
            |ui| {
                let failing: u32 = self.slack_bins.iter().filter(|b| b.hi_ps <= 0).map(|b| b.count).sum();
                if !self.slack_bins.is_empty() {
                    if failing > 0 {
                        ui.label(RichText::new(format!("≈ {failing} failing endpoints")).color(p.danger));
                    } else {
                        ui.label(theme::muted("All endpoints meet timing"));
                    }
                }
            },
            |ui| {
                if self.slack_bins.is_empty() {
                    ui.label(theme::muted("nextpnr did not print a slack histogram for this build."));
                    return;
                }
                draw_histogram(ui, &self.slack_bins);
            },
        );
    }

    // ---------------------------------------------------------------------------------------
    // Netlist tab
    // ---------------------------------------------------------------------------------------

    fn ui_schematic(&mut self, ui: &mut egui::Ui, rep: &BuildReport) -> Option<CrossProbeAction> {
        let p = pal();
        let mut action = None;
        let full = ui.available_rect_before_wrap();
        ui.allocate_rect(full, Sense::hover());
        if self.total_cells == 0 && self.top_name.is_empty() {
            ui.allocate_new_ui(egui::UiBuilder::new().max_rect(full), |ui| {
                egui::Frame::none().fill(p.bg).show(ui, |ui| {
                    ui.set_min_size(full.size());
                    theme::empty_state(ui, icon::TREE_STRUCTURE, "No netlist", "The build did not produce a netlist (post_pnr.json or synth.json).", None);
                });
            });
            return None;
        }
        let side_w = (full.width() * 0.3).clamp(240.0, 340.0).min(full.width() * 0.5);
        let canvas = Rect::from_min_max(full.min, Pos2::new(full.max.x - side_w, full.max.y));
        let side = Rect::from_min_max(Pos2::new(canvas.max.x, full.min.y), full.max);

        self.draw_schematic(ui, canvas, rep);

        // Inspector
        ui.painter().rect_filled(side, 0.0, p.panel);
        ui.painter().vline(side.left(), side.y_range(), theme::stroke(1.0, p.divider));
        ui.allocate_new_ui(egui::UiBuilder::new().max_rect(side.shrink2(Vec2::new(14.0, 12.0))), |ui| {
            egui::ScrollArea::vertical().id_salt("schem_inspector").auto_shrink([false, false]).show(ui, |ui| {
                ui.label(theme::title(if self.top_name.is_empty() { "Netlist".to_string() } else { self.top_name.clone() }));
                ui.label(theme::faint(format!("{} cells · {} nets · {}", self.total_cells, self.total_nets, self.netlist_file)));
                ui.add_space(10.0);
                theme::section_label(ui, "Resources");
                ui.add_space(2.0);
                let max = self.kind_counts.iter().copied().max().unwrap_or(1).max(1) as f32;
                for (i, k) in KINDS.iter().enumerate() {
                    let n = self.kind_counts[i];
                    if n == 0 {
                        continue;
                    }
                    let sel = self.selected_block == Some(*k);
                    let r = ui
                        .horizontal(|ui| {
                            theme::dot(ui, kind_color(*k), 4.0);
                            let txt = if sel { theme::strong(kind_name(*k)) } else { RichText::new(kind_name(*k)).color(p.text) };
                            ui.add_sized([86.0, 20.0], egui::Label::new(txt).truncate());
                            let bw = (ui.available_width() - 48.0).max(30.0);
                            theme::bar(ui, n as f32 / max, kind_color(*k), bw, 6.0);
                            ui.label(theme::mono(n.to_string()));
                        })
                        .response
                        .interact(Sense::click());
                    if r.clicked() {
                        self.selected_block = if sel { None } else { Some(*k) };
                    }
                }
                ui.add_space(12.0);
                let title = match self.selected_block {
                    Some(k) => format!("{} primitives", kind_name(k)),
                    None => "Primitives".to_string(),
                };
                ui.horizontal(|ui| {
                    theme::section_label(ui, &title);
                    if self.selected_block.is_some() && ui.add(egui::Label::new(RichText::new("Show all").size(11.5).color(p.accent)).sense(Sense::click())).clicked() {
                        self.selected_block = None;
                    }
                });
                ui.add_space(2.0);
                for (ct, cnt) in &self.cell_type_counts {
                    let k = CellKind::classify(ct, None);
                    if let Some(sel) = self.selected_block {
                        // ICESTORM_LC may hold FFs or LUTs; keep it under both.
                        if k != sel && !(ct == "ICESTORM_LC" && matches!(sel, CellKind::Ff | CellKind::Logic)) {
                            continue;
                        }
                    }
                    ui.horizontal(|ui| {
                        theme::dot(ui, kind_color(k), 3.0);
                        ui.add(egui::Label::new(theme::mono(ct)).truncate());
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            ui.label(RichText::new(cnt.to_string()).monospace().color(p.text_muted));
                        });
                    });
                }
                ui.add_space(12.0);
                for (label, ports) in [("Inputs", &self.in_ports), ("Outputs", &self.out_ports), ("Bidirectional", &self.inout_ports)] {
                    if ports.is_empty() {
                        continue;
                    }
                    theme::section_label(ui, &format!("{label} ({})", ports.len()));
                    ui.add_space(2.0);
                    for (pn, w) in ports.iter() {
                        ui.horizontal(|ui| {
                            ui.add(egui::Label::new(theme::mono(port_label(pn, *w))).truncate());
                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                ui.spacing_mut().item_spacing.x = 0.0;
                                if theme::icon_button(ui, icon::CODE, "Find in source").clicked() {
                                    action = Some(CrossProbeAction::JumpToCodeSymbol(pn.clone()));
                                }
                                if theme::icon_button(ui, icon::CPU, "Show on chip").clicked() {
                                    action = Some(CrossProbeAction::HighlightChipNet(pn.clone()));
                                }
                            });
                        });
                    }
                    ui.add_space(8.0);
                }
            });
        });
        action
    }

    fn draw_schematic(&mut self, ui: &mut egui::Ui, canvas: Rect, rep: &BuildReport) {
        let p = pal();
        let resp = ui.interact(canvas, ui.id().with("schem_canvas"), Sense::click_and_drag());
        let painter = ui.painter_at(canvas);
        painter.rect_filled(canvas, 0.0, p.bg);

        // World layout (unit: px at zoom 1 before fit).
        const MAX_PORTS: usize = 24;
        let blocks: Vec<(CellKind, usize)> = KINDS
            .iter()
            .enumerate()
            .filter(|(i, _)| self.kind_counts[*i] > 0)
            .map(|(i, k)| (*k, self.kind_counts[i]))
            .collect();
        let in_list: Vec<String> = self.in_ports.iter().chain(self.inout_ports.iter()).map(|(n, w)| port_label(n, *w)).collect();
        let out_list: Vec<String> = self.out_ports.iter().map(|(n, w)| port_label(n, *w)).collect();
        let shown = |v: &Vec<String>| v.len().min(MAX_PORTS) + usize::from(v.len() > MAX_PORTS);
        let n_rows = shown(&in_list).max(shown(&out_list)).max(1);
        let block_rows = blocks.len().div_ceil(2).max(1);
        let box_w = 440.0;
        let box_h = (n_rows as f32 * 22.0 + 64.0).max(block_rows as f32 * 84.0 + 64.0).max(220.0);
        let stub = 70.0;
        let label_w = 150.0;
        let world = Vec2::new(box_w + 2.0 * (stub + label_w), box_h + 40.0);

        // Interaction: wheel zooms around the pointer, drag pans.
        let fit = ((canvas.width() - 24.0) / world.x).min((canvas.height() - 24.0) / world.y).clamp(0.2, 2.0);
        if resp.hovered() {
            let (scroll, zoom) = ui.input(|i| (i.smooth_scroll_delta.y, i.zoom_delta()));
            let factor = if (zoom - 1.0).abs() > 1e-3 { zoom } else if scroll.abs() > 0.1 { (scroll * 0.002).exp() } else { 1.0 };
            if (factor - 1.0).abs() > 1e-4 {
                let old = self.schem_zoom;
                let new = (old * factor).clamp(0.3, 6.0);
                if let Some(mp) = resp.hover_pos() {
                    let c = canvas.center() + self.schem_pan;
                    let rel = mp - c;
                    self.schem_pan += rel - rel * (new / old);
                }
                self.schem_zoom = new;
            }
        }
        if resp.dragged() {
            self.schem_pan += resp.drag_delta();
        }
        if resp.double_clicked() {
            self.schem_zoom = 1.0;
            self.schem_pan = Vec2::ZERO;
        }
        let z = fit * self.schem_zoom;
        let center = canvas.center() + self.schem_pan;
        let to_screen = |x: f32, y: f32| Pos2::new(center.x + x * z, center.y + y * z);
        let fs = |s: f32| (s * z).clamp(7.0, 22.0);

        let top = Rect::from_min_max(to_screen(-box_w / 2.0, -box_h / 2.0), to_screen(box_w / 2.0, box_h / 2.0));
        painter.rect_filled(top, Rounding::same(8.0 * z), p.surface);
        painter.rect_stroke(top, Rounding::same(8.0 * z), theme::stroke(1.5, p.border_strong));
        painter.text(
            to_screen(-box_w / 2.0 + 14.0, -box_h / 2.0 + 18.0),
            Align2::LEFT_CENTER,
            if self.top_name.is_empty() { "top".to_string() } else { self.top_name.clone() },
            theme::semibold(fs(14.0)),
            p.text,
        );
        let sub = if rep.device.is_empty() { format!("{} cells", self.total_cells) } else { format!("{} · {} cells", rep.device, self.total_cells) };
        painter.text(to_screen(box_w / 2.0 - 14.0, -box_h / 2.0 + 18.0), Align2::RIGHT_CENTER, sub, FontId::proportional(fs(11.0)), p.text_faint);

        // Ports.
        let port_rows = |list: &Vec<String>| -> Vec<String> {
            let mut v: Vec<String> = list.iter().take(MAX_PORTS).cloned().collect();
            if list.len() > MAX_PORTS {
                v.push(format!("+{} more", list.len() - MAX_PORTS));
            }
            v
        };
        let y0 = -box_h / 2.0 + 48.0;
        let step = (box_h - 64.0) / n_rows as f32;
        for (side, list) in [(-1.0f32, port_rows(&in_list)), (1.0, port_rows(&out_list))] {
            for (i, name) in list.iter().enumerate() {
                let y = y0 + (i as f32 + 0.5) * step;
                let more = name.starts_with('+');
                let bus = name.contains('[');
                let col = if more {
                    p.text_faint
                } else if side < 0.0 && is_clock_name(name) {
                    p.cat_clock
                } else if side < 0.0 {
                    p.cat_io
                } else {
                    p.cat_ff
                };
                let edge = side * box_w / 2.0;
                let a = to_screen(edge, y);
                let b = to_screen(edge + side * stub, y);
                if !more {
                    painter.line_segment([a, b], Stroke::new(if bus { 2.5_f32 } else { 1.3_f32 }, col));
                    painter.circle_filled(a, 3.0 * z.max(0.6), col);
                }
                painter.text(
                    to_screen(edge + side * (stub + 6.0), y),
                    if side < 0.0 { Align2::RIGHT_CENTER } else { Align2::LEFT_CENTER },
                    name,
                    FontId::monospace(fs(11.0)),
                    if more { p.text_faint } else { p.text },
                );
            }
        }

        // Resource blocks inside the module.
        let bw = 180.0;
        let bh = 64.0;
        let gap = 20.0;
        let total_w = 2.0 * bw + gap;
        let mut clicked_block = None;
        let hover = resp.hover_pos();
        for (bi, (kind, cnt)) in blocks.iter().enumerate() {
            let cx = -total_w / 2.0 + (bi % 2) as f32 * (bw + gap);
            let cy = -box_h / 2.0 + 44.0 + (bi / 2) as f32 * (bh + gap);
            let r = Rect::from_min_max(to_screen(cx, cy), to_screen(cx + bw, cy + bh));
            let sel = self.selected_block == Some(*kind);
            let hov = hover.map(|h| r.contains(h)).unwrap_or(false);
            let col = kind_color(*kind);
            painter.rect_filled(r, Rounding::same(6.0 * z), if sel { col.gamma_multiply(0.18) } else if hov { p.surface_alt } else { p.surface });
            painter.rect_stroke(r, Rounding::same(6.0 * z), theme::stroke(if sel { 2.0 } else { 1.0 }, if sel || hov { col } else { p.border_strong }));
            painter.rect_filled(Rect::from_min_size(r.min, Vec2::new(4.0 * z, r.height())), Rounding { nw: 6.0 * z, sw: 6.0 * z, ne: 0.0, se: 0.0 }, col);
            painter.text(to_screen(cx + 16.0, cy + 22.0), Align2::LEFT_CENTER, kind_name(*kind), theme::medium(fs(13.0)), p.text);
            painter.text(to_screen(cx + 16.0, cy + 44.0), Align2::LEFT_CENTER, format!("{cnt} cells"), FontId::monospace(fs(11.0)), p.text_muted);
            if hov && resp.clicked() {
                clicked_block = Some(*kind);
            }
        }
        if let Some(k) = clicked_block {
            self.selected_block = if self.selected_block == Some(k) { None } else { Some(k) };
        } else if resp.clicked() {
            self.selected_block = None;
        }
        painter.text(
            canvas.left_bottom() + Vec2::new(12.0, -10.0),
            Align2::LEFT_BOTTOM,
            "Scroll to zoom · drag to pan · double-click to fit",
            FontId::proportional(11.0),
            p.text_faint,
        );
    }
}

fn port_label(name: &str, w: usize) -> String {
    if w > 1 {
        format!("{name}[{}:0]", w - 1)
    } else {
        name.to_string()
    }
}

// =============================================================================================
// Small drawing helpers
// =============================================================================================

/// Two-segment logic/routing bar.
fn split_bar(ui: &mut egui::Ui, logic_frac: f32) {
    let p = pal();
    let w = ui.available_width();
    let (rect, _) = ui.allocate_exact_size(Vec2::new(w, 8.0), Sense::hover());
    let f = logic_frac.clamp(0.0, 1.0);
    let painter = ui.painter();
    painter.rect_filled(rect, Rounding::same(4.0), p.surface_alt);
    if f <= 0.0 && logic_frac == 0.0 {
        return;
    }
    let split = rect.left() + rect.width() * f;
    let gap = 1.0;
    if f > 0.0 {
        painter.rect_filled(
            Rect::from_min_max(rect.min, Pos2::new((split - gap).max(rect.left()), rect.bottom())),
            Rounding { nw: 4.0, sw: 4.0, ne: 0.0, se: 0.0 },
            p.cat_logic,
        );
    }
    if f < 1.0 {
        painter.rect_filled(
            Rect::from_min_max(Pos2::new((split + gap).min(rect.right()), rect.top()), rect.max),
            Rounding { nw: 0.0, sw: 0.0, ne: 4.0, se: 4.0 },
            p.cat_clock,
        );
    }
}

fn table_header(ui: &mut egui::Ui, w: f32, cols: &[f32], names: &[&str], right: &[bool]) {
    let p = pal();
    let (rect, _) = ui.allocate_exact_size(Vec2::new(w, 24.0), Sense::hover());
    let mut x = rect.left();
    for (i, n) in names.iter().enumerate() {
        let cw = cols[i] * w;
        let (pos, align) = if right.get(i).copied().unwrap_or(false) {
            (Pos2::new(x + cw - 10.0, rect.center().y), Align2::RIGHT_CENTER)
        } else {
            (Pos2::new(x + 8.0, rect.center().y), Align2::LEFT_CENTER)
        };
        ui.painter().text(pos, align, n.to_uppercase(), theme::semibold(10.5), p.text_faint);
        x += cw;
    }
    ui.painter().hline(rect.x_range(), rect.bottom(), theme::stroke(1.0, p.border));
}

/// A table row with hover highlight; `body` receives the row ui and the row width.
fn table_row(ui: &mut egui::Ui, w: f32, h: f32, idx: usize, body: impl FnOnce(&mut egui::Ui, f32)) {
    let p = pal();
    let bg = ui.painter().add(egui::Shape::Noop);
    let r = ui
        .allocate_ui_with_layout(Vec2::new(w, h), Layout::left_to_right(Align::Center), |ui| {
            ui.set_min_size(Vec2::new(w, h));
            ui.spacing_mut().item_spacing.x = 0.0;
            body(ui, w);
        })
        .response;
    let hovered = ui.rect_contains_pointer(r.rect);
    let fill = if hovered {
        p.surface_alt
    } else if idx % 2 == 1 {
        p.surface_alt.gamma_multiply(0.5)
    } else {
        Color32::TRANSPARENT
    };
    ui.painter().set(bg, egui::Shape::rect_filled(r.rect, Rounding::same(4.0), fill));
}

fn cell(ui: &mut egui::Ui, w: f32, right: bool, add: impl FnOnce(&mut egui::Ui)) {
    let h = ui.available_height();
    let layout = if right { Layout::right_to_left(Align::Center) } else { Layout::left_to_right(Align::Center) };
    ui.allocate_ui_with_layout(Vec2::new(w, h), layout, |ui| {
        ui.set_min_size(Vec2::new(w, h));
        ui.set_max_width(w);
        ui.spacing_mut().item_spacing.x = 4.0;
        if right {
            ui.add_space(10.0);
        } else {
            ui.add_space(8.0);
        }
        add(ui);
    });
}

/// "Nice" tick step (1, 2, 5 × 10^k) for roughly `n` ticks across `range`.
fn nice_step(range: f64, n: usize) -> f64 {
    if range <= 0.0 || !range.is_finite() {
        return 1.0;
    }
    let raw = range / n.max(1) as f64;
    let mag = 10f64.powf(raw.log10().floor());
    let norm = raw / mag;
    let m = if norm < 1.5 {
        1.0
    } else if norm < 3.0 {
        2.0
    } else if norm < 7.0 {
        5.0
    } else {
        10.0
    };
    m * mag
}

fn draw_histogram(ui: &mut egui::Ui, bins: &[SlackBin]) {
    let p = pal();
    let w = ui.available_width();
    let (rect, resp) = ui.allocate_exact_size(Vec2::new(w, 220.0), Sense::hover());
    let painter = ui.painter_at(rect);
    let plot = Rect::from_min_max(Pos2::new(rect.left() + 44.0, rect.top() + 18.0), Pos2::new(rect.right() - 8.0, rect.bottom() - 40.0));
    let lo = bins.first().map(|b| b.lo_ps).unwrap_or(0) as f64 / 1000.0;
    let hi = bins.last().map(|b| b.hi_ps).unwrap_or(1) as f64 / 1000.0;
    let span = (hi - lo).max(1e-6);
    let max_c = bins.iter().map(|b| b.count).max().unwrap_or(1).max(1) as f64;
    let xs = |ns: f64| plot.left() + ((ns - lo) / span) as f32 * plot.width();
    let ys = |c: f64| plot.bottom() - (c / max_c) as f32 * plot.height();

    // Y grid + ticks.
    let ystep = nice_step(max_c, 4).max(1.0);
    let mut yv = 0.0;
    while yv <= max_c + 1e-9 {
        let y = ys(yv);
        painter.hline(plot.x_range(), y, theme::stroke(1.0, p.border.gamma_multiply(if yv == 0.0 { 1.0 } else { 0.6 })));
        painter.text(Pos2::new(plot.left() - 6.0, y), Align2::RIGHT_CENTER, format!("{yv:.0}"), FontId::monospace(10.0), p.text_faint);
        yv += ystep;
    }
    painter.text(Pos2::new(rect.left(), rect.top() + 4.0), Align2::LEFT_TOP, "Endpoints", FontId::proportional(11.0), p.text_muted);

    // X ticks.
    let xstep = nice_step(span, ((plot.width() / 90.0) as usize).max(2));
    let mut xv = (lo / xstep).ceil() * xstep;
    while xv <= hi + 1e-9 {
        let x = xs(xv);
        painter.vline(x, plot.bottom()..=plot.bottom() + 4.0, theme::stroke(1.0, p.border_strong));
        let v = if xv.abs() < xstep * 1e-6 { 0.0 } else { xv };
        painter.text(Pos2::new(x, plot.bottom() + 7.0), Align2::CENTER_TOP, format!("{v:.1}"), FontId::monospace(10.0), p.text_faint);
        xv += xstep;
    }
    painter.text(Pos2::new(plot.center().x, rect.bottom() - 2.0), Align2::CENTER_BOTTOM, "Slack (ns)", FontId::proportional(11.0), p.text_muted);

    // Bars.
    let hover = resp.hover_pos();
    let mut hovered_bin = None;
    for b in bins {
        let x0 = xs(b.lo_ps as f64 / 1000.0) + 1.0;
        let x1 = (xs(b.hi_ps as f64 / 1000.0) - 1.0).max(x0 + 1.0);
        let col_rect = Rect::from_min_max(Pos2::new(x0 - 1.0, plot.top()), Pos2::new(x1 + 1.0, plot.bottom()));
        let hov = hover.map(|h| col_rect.contains(h)).unwrap_or(false);
        if hov {
            painter.rect_filled(col_rect, Rounding::ZERO, p.surface_alt);
            hovered_bin = Some(b.clone());
        }
        if b.count > 0 {
            let top = ys(b.count as f64).min(plot.bottom() - 2.0);
            let r = Rect::from_min_max(Pos2::new(x0, top), Pos2::new(x1, plot.bottom()));
            let base = if b.hi_ps <= 0 || b.lo_ps < 0 { p.danger } else { p.accent };
            let rr = ((x1 - x0) / 2.0).min(3.0);
            painter.rect_filled(r, Rounding { nw: rr, ne: rr, sw: 0.0, se: 0.0 }, if hov { base } else { base.gamma_multiply(0.85) });
        }
    }
    // Zero line.
    if lo < 0.0 && hi > 0.0 {
        let x = xs(0.0);
        painter.vline(x, plot.y_range(), theme::stroke(1.0, p.text_muted));
        painter.text(Pos2::new(x + 4.0, plot.top()), Align2::LEFT_TOP, "0 ns", FontId::proportional(10.5), p.text_muted);
    }
    if let Some(b) = hovered_bin {
        resp.on_hover_ui_at_pointer(|ui| {
            ui.label(theme::mono(format!("{:.3} to {:.3} ns", b.lo_ps as f64 / 1000.0, b.hi_ps as f64 / 1000.0)));
            ui.label(theme::muted(format!("≈ {} endpoints", b.count)));
        });
    }
}

// =============================================================================================
// Tests
// =============================================================================================

#[cfg(test)]
mod tests {
    use super::*;

    const BEST: &str = include_str!("../testdata/ice40_hx1k_best.log");
    const FAIL: &str = include_str!("../testdata/ice40_hx1k_timing_fail.log");

    const TIMER: &str = "Resolvable net names on path:\r\n\
            1.491 ns ..  3.901 ns crc[2][2]\r\n\
            5.133 ns ..  8.086 ns temp[2]\r\n\
            lcout -> dout[2]$SB_IO_OUT\r\n\r\n\
            Total number of logic levels: 3\r\n\
            Total path delay: 12.11 ns (82.56 MHz)\r\n";

    #[test]
    fn signoff_uses_only_the_matching_icetime_path() {
        let mut view = AnalysisView::new();
        view.timing = parse_timing_log(BEST);
        view.select_report(0);
        view.signoff_path = IceTimePath::parse(TIMER.into());
        let mut report = BuildReport {
            timing_source: "icetime (IceStorm timing data)".into(),
            fmax: 82.56,
            ..Default::default()
        };
        let path = view.icetime_path(&report).unwrap();
        assert_eq!(path.endpoints.as_deref(), Some("crc[2][2] → dout[2]"));
        assert_eq!((path.delay_ns, path.levels), (12.11, 3));
        assert_eq!(path.report, TIMER);
        view.select_report(1);
        assert_eq!(view.icetime_path(&report).unwrap().levels, 3);
        assert!(view.path_as_text().starts_with("nextpnr critical path"));
        report.fmax = 82.57;
        assert!(view.icetime_path(&report).is_none());
        report.fmax = 82.56;
        report.timing_source = "nextpnr-ice40".into();
        assert!(view.icetime_path(&report).is_none());
    }

    #[test]
    fn signoff_tolerates_missing_names_and_rejects_bad_totals() {
        let (_, totals) = TIMER.split_once("\r\n\r\n").unwrap();
        assert!(IceTimePath::parse(totals.to_owned()).unwrap().endpoints.is_none());
        assert!(IceTimePath::parse("truncated".into()).is_none());
        for bad in ["NaN", "inf", "-1", "0", "bad"] {
            assert!(IceTimePath::parse(TIMER.replace("82.56", bad)).is_none());
            assert!(IceTimePath::parse(TIMER.replace("12.11", bad)).is_none());
        }
    }

    const FLAT: &[u8] = br#"{"modules":{"top":{
        "ports":{"q":{"direction":"output","bits":[1,2]}},
        "cells":{"a":{"type":"ICESTORM_LC","parameters":{"DFF_ENABLE":"0001"}},
                 "b":{"type":"ICESTORM_LC","attributes":{"BEL":"X4/Y3/lc0"}}},
        "netnames":{"q":{"hide_name":0,"attributes":{"ROUTING":"wires"}},"tmp":{"hide_name":1},"other":{}}
    }}}"#;

    #[test]
    fn flat_summary_keeps_registers_ports_and_visible_nets() {
        let s = summarize_flat(FLAT).unwrap();
        assert_eq!(s, parse_netlist_summary(&serde_json::from_slice(FLAT).unwrap()));
        assert_eq!(s.kind_counts[kind_index(CellKind::Ff)], 1);
        assert_eq!(s.kind_counts[kind_index(CellKind::Logic)], 1);
        assert_eq!(s.total_nets, 2);
        assert_eq!(s.out_ports, [("q".into(), 2)]);
        assert!(read_summary(b"truncated").is_none());
    }

    #[test]
    fn timing_defers_netlist_until_requested_and_refreshes_after_rebuild() {
        let dir = std::env::temp_dir().join(format!("timing_view_{}_{}", std::process::id(),
            SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&dir).unwrap();
        fs::write(dir.join("best.log"), BEST).unwrap();
        fs::write(dir.join("synth.json"), FLAT).unwrap();
        let mut view = AnalysisView::new();
        view.load_timing(&dir);
        assert!(view.has_log && view.signoff_path.is_none());
        assert!(view.netlist_file.is_empty() && view.top_name.is_empty());
        view.load_from_build(&dir);
        assert_eq!(view.netlist_file, "synth.json");
        assert_eq!(view.total_cells, 2);

        fs::write(dir.join("timing.txt"), TIMER).unwrap();
        fs::write(dir.join("post_pnr.json"), br#"{"modules":{"placed":{"ports":{},"cells":{},"netnames":{}}}}"#).unwrap();
        view.last_check = None;
        view.load_timing(&dir);
        assert_eq!(view.signoff_path.as_ref().unwrap().levels, 3);
        assert_eq!(view.total_cells, 0);
        assert!(view.top_name.is_empty());
        view.load_from_build(&dir);
        assert_eq!(view.netlist_file, "post_pnr.json");
        assert_eq!(view.top_name, "placed");

        fs::remove_file(dir.join("timing.txt")).unwrap();
        view.reload();
        assert!(view.signoff_path.is_none());
        assert_eq!(view.top_name, "placed");
        for file in ["best.log", "synth.json", "post_pnr.json"] {
            fs::remove_file(dir.join(file)).unwrap();
        }
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn parses_three_separate_reports() {
        let t = parse_timing_log(BEST);
        assert_eq!(t.reports.len(), 3, "clock + two cross-domain reports");
        let i = t.default_report_index().unwrap();
        let r = &t.reports[i];
        assert!(r.clock_to_clock);
        assert_eq!(r.from, "clk$SB_IO_IN_$glb_clk");
        assert_eq!(r.title(), "clk → clk");
        assert_eq!(r.hops.len(), 7);
        assert!((r.logic_ns - 1.65).abs() < 1e-9);
        assert!((r.route_ns - 3.08).abs() < 1e-9);
        assert!((r.total_ns() - 4.73).abs() < 1e-9);
        assert_eq!(r.logic_levels(), 2);

        let h0 = &r.hops[0];
        assert_eq!(h0.kind_tag, "clk-to-q");
        assert!((h0.delta_ns - 0.54).abs() < 1e-9);
        assert_eq!(h0.element, "crc[1]_SB_DFFSS_Q_14_D_SB_LUT4_O_LC.O");
        assert!(!h0.is_net);

        let h1 = &r.hops[1];
        assert!(h1.is_net);
        assert_eq!(h1.kind_tag, "routing");
        assert_eq!(h1.element, "crc[1][15]");
        assert_eq!(h1.from_xy, Some((2, 4)));
        assert_eq!(h1.to_xy, Some((7, 4)));
        assert_eq!(h1.sink, "dout_SB_DFF_Q_D_SB_LUT4_O_I3_SB_LUT4_O_1_I3_SB_LUT4_O_LC.I1");
        let src = h1.user_source().unwrap();
        assert_eq!(src.file, "src/crc8.v");
        assert_eq!(src.line, 11);

        // Library locations are recognised and not offered as user source.
        let h3 = &r.hops[3];
        assert_eq!(h3.defined_in.len(), 1);
        assert!(h3.defined_in[0].is_library());
        assert!(h3.user_source().is_none());
        assert_eq!(h3.defined_in[0].line, 6);

        assert_eq!(r.hops.last().unwrap().kind_tag, "setup");

        let x = &t.reports[1];
        assert!(!x.clock_to_clock);
        assert_eq!(x.title(), "Inputs → clk");
        assert!((x.total_ns() - 6.71).abs() < 1e-9);
        assert_eq!(t.reports[2].title(), "clk → Outputs");
        assert_eq!(t.reports[2].hops.len(), 2);
    }

    #[test]
    fn keeps_final_clock_and_histogram() {
        let t = parse_timing_log(BEST);
        assert_eq!(t.clocks.len(), 1);
        let c = &t.clocks[0];
        assert!((c.fmax_mhz - 211.33).abs() < 1e-9);
        assert!((c.target_mhz - 100.0).abs() < 1e-9);
        assert!(c.pass);
        assert!(c.slack_ns() > 5.0);
        assert_eq!(c.display_name(), "clk");
        assert_eq!(t.slack_bins.len(), 20, "only the post-route histogram");
        assert_eq!(t.slack_bins[0].lo_ps, 5268);
        assert_eq!(t.slack_bins.last().unwrap().count, 60 * 3);
        assert_eq!(t.io_delays.len(), 2);
        assert!((t.io_delays[0].delay_ns - 6.70).abs() < 1e-9);
    }

    #[test]
    fn parses_failing_log() {
        let t = parse_timing_log(FAIL);
        let c = &t.clocks[0];
        assert!(!c.pass, "ERROR: prefixed final Fmax line");
        assert!((c.fmax_mhz - 190.99).abs() < 1e-9);
        assert!((c.target_mhz - 900.0).abs() < 1e-9);
        assert!(c.slack_ns() < 0.0);
        assert_eq!(t.reports.len(), 3);
        let r = &t.reports[t.default_report_index().unwrap()];
        assert!(r.clock_to_clock);
        assert!((r.total_ns() - 5.24).abs() < 1e-9);
        assert!(!r.hops.is_empty());
        assert!(t.slack_bins.iter().all(|b| b.hi_ps <= 0));
    }

    #[test]
    fn parses_legacy_hop_format() {
        let log = "Info: Critical path report for clock 'clk' (posedge -> posedge):\n\
                   Info: curr total\n\
                   Info:  0.5  0.5  Source ctr_SB_DFF_Q_D_SB_LUT4_O_LC.O\n\
                   Info:  0.6  1.1    Net ctr[0] budget 41.000000 ns (1,1) -> (1,2)\n\
                   Info:                Sink ctr_SB_LUT4_O_LC.I0\n\
                   Info:  0.4  1.5  Setup ctr_SB_LUT4_O_LC.I0\n\
                   Info: 0.90 ns logic, 0.60 ns routing\n\
                   Info:  0.4 ns  0.4 ns  Source foo.Q\n";
        let t = parse_timing_log(log);
        assert_eq!(t.reports.len(), 1);
        let r = &t.reports[0];
        assert_eq!(r.hops.len(), 3);
        assert!(r.hops[1].is_net);
        assert_eq!(r.hops[1].element, "ctr[0]");
        assert_eq!(r.hops[1].to_xy, Some((1, 2)));
        assert_eq!(r.hops[2].kind_tag, "setup");
        let h = parse_crit_hop("0.4 ns  0.4 ns  Source foo.Q").unwrap();
        assert!((h.total_ns - 0.4).abs() < 1e-9);
    }

    #[test]
    fn malformed_lines_do_not_panic() {
        for l in ["[", "[ 1, ) |", "Info: [abc, def) |**", "Max delay ->:", "Critical path report for clock '", "Info: Defined in:", "x:y:z"] {
            let _ = parse_timing_log(l);
        }
        assert!(parse_slack_bin("[ 12").is_none());
        assert!(parse_source_loc("nofile").is_none());
        assert_eq!(parse_source_loc(r"D:\a\b.v:6.21-6.22").unwrap().file, r"D:\a\b.v");
    }

    #[test]
    fn probe_tokens() {
        assert_eq!(chip_probe_token("dout_SB_DFF_Q_D_SB_LUT4_O_LC.O", false), "dout_SB_DFF_Q_D_SB_LUT4_O_LC");
        assert_eq!(chip_probe_token("crc[1][15]", true), "crc[1][15]");
        assert_eq!(code_symbol("dout_SB_DFF_Q_D_SB_LUT4_O_LC.O", false), "dout");
        assert_eq!(code_symbol("crc[1][15]", true), "crc");
        assert_eq!(code_symbol("u_core.state_q[2]", true), "state_q");
        assert_eq!(code_symbol("par[4]$SB_IO_OUT", true), "par");
    }

    #[test]
    fn top_module_uses_attribute() {
        let v: Value = serde_json::from_str(
            r#"{"modules":{
                "aaa_sub":{"attributes":{},"ports":{},"cells":{}},
                "crc8":{"attributes":{"top":"00000000000000000000000000000001"},
                        "ports":{"clk":{"direction":"input","bits":[2]},"din":{"direction":"input","bits":[3,4,5,6]},
                                 "par":{"direction":"output","bits":[7]}},
                        "cells":{"a":{"type":"SB_LUT4"},"b":{"type":"SB_DFF"},"c":{"type":"aaa_sub"}},
                        "netnames":{"n1":{"hide_name":0},"n2":{"hide_name":1}}}}}"#,
        )
        .unwrap();
        let s = parse_netlist_summary(&v);
        let bytes = serde_json::to_vec(&v).unwrap();
        assert!(summarize_flat(&bytes).is_none());
        assert_eq!(read_summary(&bytes), Some(s.clone()));
        assert_eq!(s.top_name, "crc8");
        assert_eq!(s.in_ports[0].0, "clk");
        assert_eq!(s.in_ports[1], ("din".to_string(), 4));
        assert_eq!(s.total_cells, 3);
        assert_eq!(s.total_nets, 1);

        // Without the attribute: the module nobody instantiates.
        let v2: Value = serde_json::from_str(r#"{"modules":{"aaa_sub":{"cells":{}},"zz_top":{"cells":{"u":{"type":"aaa_sub"}}}}}"#).unwrap();
        assert_eq!(find_top_module(v2["modules"].as_object().unwrap()).as_deref(), Some("zz_top"));
    }

    #[test]
    fn nice_steps() {
        assert_eq!(nice_step(10.0, 5), 2.0);
        assert_eq!(nice_step(3.3, 4), 1.0);
        assert!((nice_step(0.9, 4) - 0.2).abs() < 1e-12);
    }
}
