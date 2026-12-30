// SPDX-License-Identifier: MPL-2.0
//! Optional named-port adapter for a user's DUT. No expressions or raw HDL
//! are interpolated from the port map.
use super::*;

#[derive(Clone, Default)]
pub(super) struct Adapter {
    pub custom: bool,
    pub vhdl: bool,
    pub top: String,
    pub ports: String,
    pub divider: u32,
    pub files: Vec<PathBuf>,
    /// Inputs held high.
    pub idle: Vec<String>,
    /// Optional DUT port widths (in bits) for narrower-than-panel `led`/`sw`/`btn` bindings.
    pub widths: std::collections::BTreeMap<String, usize>,
    /// Optional project directory for `$readmemh` data files and includes.
    pub project_dir: Option<PathBuf>,
    /// Dirty project-local buffers (project-relative path -> content) overlaid on top of disk
    /// files when compiling the Virtual FPGA session.
    pub overlays: std::collections::BTreeMap<PathBuf, String>,
    /// Preload-time snapshots of project dependency files (both clean and dirty, including
    /// read-only shared `SRCS` entries) so clean children cannot drift mid-session.
    pub dep_snapshots: std::collections::BTreeMap<PathBuf, String>,
    /// When true (project preload), `stage_session_files` runs 100% isolated inside the temp run
    /// directory using only preload-time snapshots (`data_snapshots`, `header_snapshots`,
    /// `dep_snapshots`, `overlays`) and never passes live project/parent directories to `-I`.
    pub isolated_snapshot: bool,
    /// Preload-time snapshots of memory/data files (`.hex`/`.mem`/`.bin`/`.mif`/...) keyed by
    /// validated project-relative path (dirty editor buffers overlaid).
    pub data_snapshots: std::collections::BTreeMap<PathBuf, Vec<u8>>,
    /// Preload-time snapshots of included headers (`.vh`/`.svh`/`.inc`, including nested subdirs
    /// and external `SRCS` parent dirs) keyed by validated relative path under `<temp>/inc/`.
    pub header_snapshots: std::collections::BTreeMap<PathBuf, String>,
    /// Relative directories under `<temp>/inc/` to pass via `-I` when `isolated_snapshot` is true.
    pub header_include_dirs: Vec<PathBuf>,
    /// Non-fatal diagnostics from `auto_match_ports` (e.g., unbound inputs or oversized buses).
    pub warnings: Vec<String>,
    pub system: Option<SystemPart>,
}

/// What only a generated system needs.
#[derive(Clone, Default)]
pub(super) struct SystemPart {
    /// Declares the pins of the blocks, with the levels of unused ones.
    pub wires: String,
    pub connections: String,
    pub parameters: String,
    /// Its sources and its program are copied from this folder.
    pub project: Option<PathBuf>,
}

pub(super) const GROUPS: &[(&str, &str)] = &[
    ("SPI", "spi_cs_n spi_sck spi_mosi spi_miso"),
    ("I2C", "scl sda"),
    ("RAM", "ram_we ram_addr ram_din ram_dout"),
    ("Video", "video_valid video_sof video_rgb"),
];
const MODELS: &str = include_str!("../../../lib/sim/panel.sv");

fn identifier(name: &str) -> bool {
    name.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
        && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
}

impl Adapter {
    pub fn maps(&self, signal: &str) -> bool {
        self.custom
            && self
                .ports
                .split_ascii_whitespace()
                .any(|word| word.split('=').next() == Some(signal))
    }

    pub fn use_top(&mut self, top: &str, layout: &Panel) {
        self.top = top.into();
        self.custom = true;
        self.ports = "clk led".into();
        if layout.board.is_some_and(|b| b.clk_n.is_some()) {
            self.ports += " clk_n";
        }
        self.divider = (layout.mhz() * 1e6 / 115200.).round() as u32;
    }

    pub fn instance(&self, layout: &Panel) -> Result<String, String> {
        if !identifier(&self.top) {
            return Err("Enter a simple top module or entity name.".into());
        }
        let mut used = std::collections::BTreeSet::new();
        let mut actual = std::collections::BTreeSet::new();
        let mut ports = Vec::new();
        let mut extra_assigns = String::new();
        for item in self.ports.split_ascii_whitespace() {
            let (signal, port) = item.split_once('=').unwrap_or((item, item));
            if !identifier(port) || !actual.insert(port) || !used.insert(signal) {
                return Err(format!("Invalid or duplicate port mapping: {item}"));
            }
            let wire = match signal {
                "clk_n" => "~clk".into(),
                "rst_n" => "~rst".into(),
                "rst" | "uart_rx" | "uart_tx" | "gpio_in" | "gpio_out" => signal.into(),
                s if GROUPS
                    .iter()
                    .any(|(_, group)| group.split_whitespace().any(|k| k == s)) =>
                {
                    signal.into()
                }
                _ => {
                    let Some((_, width, _)) =
                        layout.ports().into_iter().find(|(k, _, _)| *k == signal)
                    else {
                        return Err(format!("No {signal} signal on this panel."));
                    };
                    let dut_w = self.widths.get(signal).copied();
                    if matches!(signal, "sw" | "btn") {
                        match dut_w {
                            Some(1) => format!("{signal}[0]"),
                            Some(w) if w > 1 && w < width => format!("{signal}[{}:0]", w - 1),
                            _ => format!("{signal}[{}:0]", width - 1),
                        }
                    } else if signal == "led" {
                        match dut_w {
                            Some(w) if w >= 1 && w < width => {
                                let pad = width - w;
                                let off = if layout.low() { "1" } else { "0" }.repeat(pad);
                                extra_assigns.push_str(&format!(
                                    "assign led[{}:{}] = {pad}'b{off};\n    ",
                                    width - 1,
                                    w
                                ));
                                if w == 1 {
                                    "led[0]".into()
                                } else {
                                    format!("led[{}:0]", w - 1)
                                }
                            }
                            _ => signal.into(),
                        }
                    } else {
                        signal.into()
                    }
                }
            };
            ports.push(format!(".{port}({wire})"));
        }
        ports.extend(self.idle.iter().map(|port| format!(".{port}(1'b1)")));
        if !used.contains("clk") {
            return Err("Include clk or map it with clk=your_clock.".into());
        }
        for (name, group) in GROUPS.iter().copied().chain([("Display", "an seg")]) {
            if group.split_whitespace().any(|k| used.contains(k))
                && !group.split_whitespace().all(|k| used.contains(k))
            {
                return Err(format!("{name} requires all of {group}."));
            }
        }
        let mut model = String::new();
        if used.contains("uart_rx") || used.contains("uart_tx") {
            if !(4..=100_000).contains(&self.divider) {
                return Err("Set UART clocks per bit between 4 and 100000.".into());
            }
            model += &format!("wire uart_rx,uart_tx;\n    ff_uart_host #(.DIV({})) host(clk,send_byte,uart_rx,uart_tx);\n    ",self.divider);
        }
        if used.contains("scl") {
            model += "tri scl,sda;\n    ff_i2c_target i2c(scl,sda);\n    ";
        }
        if used.contains("spi_sck") {
            model += "wire spi_cs_n,spi_sck,spi_mosi,spi_miso;\n    ff_spi_loop spi(spi_cs_n,spi_sck,spi_mosi,spi_miso);\n    ";
        }
        if used.contains("ram_we") {
            model += "wire ram_we; wire [7:0] ram_addr,ram_din,ram_dout;\n    ff_panel_ram ram(clk,ram_we,ram_addr,ram_din,ram_dout);\n    ";
        }
        if used.contains("video_valid") {
            model += "wire video_valid,video_sof; wire [7:0] video_rgb;\n    ff_video_sink sink(clk,video_valid,video_sof,video_rgb);\n    ";
        }
        if used.contains("gpio_out") {
            model += "wire [7:0] gpio_out;\n    always @(gpio_out) $display(\"BUS:GPIO %02x\",gpio_out);\n    ";
        }
        let none = SystemPart::default();
        let s = self.system.as_ref().unwrap_or(&none);
        Ok(format!("{}{extra_assigns}{model}{} {}dut({}{});", s.wires, self.top, s.parameters, ports.join(","), s.connections))
    }

    pub fn bench(&self, layout: &Panel, record: bool) -> Result<String, String> {
        let dut = self.instance(layout)?;
        let mut bench = layout.render(
            &dut,
            "cycle; rst=0;",
            self.maps("seg"),
            false,
            record,
            self.maps("clk_n") || layout.board.is_some_and(|b| b.clk_n.is_some()),
        );
        bench.push_str(MODELS);
        Ok(bench)
    }
}

fn port_exact_width(p: &chip_planner::HdlPort) -> Option<usize> {
    match p.width_info() {
        chip_planner::PortWidth::Scalar => Some(1),
        chip_planner::PortWidth::Known(w) => usize::try_from(w).ok(),
        chip_planner::PortWidth::Unresolved => None,
    }
}

pub(super) struct AutoMatchResult {
    pub ports: String,
    pub widths: std::collections::BTreeMap<String, usize>,
    pub warnings: Vec<String>,
}

fn is_disqualified_clock_token(tok: &str) -> bool {
    matches!(
        tok,
        "en" | "ena"
            | "enable"
            | "ce"
            | "valid"
            | "vld"
            | "rdy"
            | "ready"
            | "div"
            | "divider"
            | "cnt"
            | "count"
            | "sel"
            | "mux"
            | "gate"
            | "out"
            | "o"
            | "err"
            | "lock"
            | "locked"
            | "rst"
            | "reset"
            | "req"
            | "ack"
            | "irq"
            | "int"
            | "spi"
            | "sck"
            | "scl"
            | "i2c"
            | "uart"
            | "baud"
            | "tick"
            | "pulse"
            | "strobe"
            | "stb"
            | "phase"
            | "mode"
            | "cfg"
            | "ctrl"
            | "stat"
            | "n"
            | "neg"
            | "ib"
            | "b"
            | "rx"
            | "tx"
            | "adc"
            | "dac"
            | "ddr"
            | "ram"
            | "mem"
            | "jtag"
            | "tck"
    )
}

fn is_freq_token(tok: &str) -> bool {
    let digits_end = tok.bytes().take_while(|b| b.is_ascii_digit()).count();
    if digits_end == 0 {
        return false;
    }
    let suffix = &tok[digits_end..];
    matches!(suffix, "" | "k" | "m" | "g" | "hz" | "khz" | "mhz" | "ghz")
}

fn is_fallback_clock_name(name: &str) -> bool {
    let lo = name.to_ascii_lowercase();
    if lo == "clkn" || lo.ends_with("_n") || lo.ends_with("_neg") || lo.ends_with("_ib") {
        return false;
    }
    let toks: Vec<&str> = lo.split('_').filter(|t| !t.is_empty()).collect();
    if toks.len() < 2 || toks.iter().any(|t| is_disqualified_clock_token(t)) {
        return false;
    }
    // `clk_<freq>` (e.g. `clk_50`, `clk_100mhz`, `clk_12m`, `clk_50_p`)
    if matches!(toks[0], "clk" | "clock") {
        let rest = if toks.last() == Some(&"p") {
            &toks[1..toks.len() - 1]
        } else {
            &toks[1..]
        };
        return rest.len() == 1 && is_freq_token(rest[0]);
    }
    // `<prefix>_clk`, `<prefix>_clk_p`, `<prefix>_clock`, `<prefix>_clock_p`
    let core = if toks.last() == Some(&"p") {
        &toks[..toks.len() - 1]
    } else {
        &toks[..]
    };
    core.len() >= 2 && matches!(core.last().copied(), Some("clk" | "clock"))
}

fn diff_clock_partners(clk_name: &str) -> Vec<String> {
    let lo = clk_name.to_ascii_lowercase();
    if lo == "clk" {
        return vec!["clk_n".into(), "clkn".into(), "clk_neg".into(), "clk_ib".into()];
    }
    if let Some(stem) = lo.strip_suffix("_p") {
        return vec![format!("{stem}_n")];
    }
    vec![format!("{lo}_n")]
}

/// Automatically matches a DUT's parsed top-level ports to Virtual FPGA panel signals.
/// Validates directions and exact/supported widths for every signal (including peripheral groups
/// and differential clock pairs), returning the adapter port map, widths, and clear warnings for
/// skipped incompatible ports or unbound DUT inputs.
pub(super) fn auto_match_ports(
    ports: &[chip_planner::HdlPort],
    layout: &Panel,
    vhdl: bool,
) -> AutoMatchResult {
    use chip_planner::PortDir;
    let mut bindings: Vec<String> = Vec::new();
    let mut widths = std::collections::BTreeMap::new();
    let mut warnings: Vec<String> = Vec::new();
    let mut claimed: std::collections::HashSet<usize> = std::collections::HashSet::new();

    let fmt_port = |name: &str| {
        if vhdl {
            name.to_ascii_lowercase()
        } else {
            name.to_string()
        }
    };
    let push_binding = |bindings: &mut Vec<String>, signal: &str, port: &str| {
        if signal == port {
            bindings.push(signal.to_string());
        } else {
            bindings.push(format!("{signal}={port}"));
        }
    };
    let find_exact_name = |aliases: &[&str], dir_ok: fn(PortDir) -> bool, claimed: &std::collections::HashSet<usize>| -> Option<usize> {
        for &alias in aliases {
            if let Some((idx, _)) = ports
                .iter()
                .enumerate()
                .find(|(i, p)| !claimed.contains(i) && dir_ok(p.dir) && p.name.eq_ignore_ascii_case(alias))
            {
                return Some(idx);
            }
        }
        None
    };
    let find_exact_width = |aliases: &[&str], dir_ok: fn(PortDir) -> bool, exact_w: usize, claimed: &std::collections::HashSet<usize>| -> Option<usize> {
        for &alias in aliases {
            if let Some((idx, _)) = ports.iter().enumerate().find(|(i, p)| {
                !claimed.contains(i)
                    && dir_ok(p.dir)
                    && port_exact_width(p) == Some(exact_w)
                    && p.name.eq_ignore_ascii_case(alias)
            }) {
                return Some(idx);
            }
        }
        None
    };

    let is_in = |d: PortDir| d == PortDir::In;
    let is_out = |d: PortDir| d == PortDir::Out;
    let is_inout = |d: PortDir| d == PortDir::InOut;
    let is_scl_dir = |d: PortDir| matches!(d, PortDir::InOut | PortDir::Out);

    // 1. Primary clock input (exact aliases first, then strict unambiguous fallback)
    let clk_idx = find_exact_width(
        &["clk", "clock", "sys_clk", "clk_in", "clk_i", "i_clk", "clk_p", "sys_clk_p", "mclk", "sysclk"],
        is_in,
        1,
        &claimed,
    )
    .or_else(|| {
        let candidates: Vec<usize> = ports
            .iter()
            .enumerate()
            .filter_map(|(i, p)| {
                (!claimed.contains(&i)
                    && p.dir == PortDir::In
                    && port_exact_width(p) == Some(1)
                    && is_fallback_clock_name(&p.name))
                .then_some(i)
            })
            .collect();
        if candidates.len() == 1 {
            Some(candidates[0])
        } else {
            if candidates.len() > 1 {
                let names: Vec<&str> = candidates.iter().map(|&i| ports[i].name.as_str()).collect();
                warnings.push(format!(
                    "Multiple candidate clock inputs ({}) found; map clk=<port> explicitly.",
                    names.join(", ")
                ));
            }
            None
        }
    });
    if let Some(i) = clk_idx {
        claimed.insert(i);
        push_binding(&mut bindings, "clk", &fmt_port(&ports[i].name));

        // 2. Unambiguous differential negative clock pair derived from the matched `clk` port.
        let expected_neg = diff_clock_partners(&ports[i].name);
        let neg_candidates: Vec<usize> = ports
            .iter()
            .enumerate()
            .filter_map(|(j, p)| {
                (!claimed.contains(&j)
                    && p.dir == PortDir::In
                    && port_exact_width(p) == Some(1)
                    && expected_neg.iter().any(|cand| p.name.eq_ignore_ascii_case(cand)))
                .then_some(j)
            })
            .collect();
        if neg_candidates.len() == 1 {
            let ni = neg_candidates[0];
            claimed.insert(ni);
            push_binding(&mut bindings, "clk_n", &fmt_port(&ports[ni].name));
        } else if neg_candidates.len() > 1 {
            let names: Vec<&str> = neg_candidates.iter().map(|&j| ports[j].name.as_str()).collect();
            warnings.push(format!(
                "Ambiguous differential clock partners ({}) for {}; map clk_n=<port> explicitly.",
                names.join(", "),
                ports[i].name
            ));
        }
    }

    // 3. Reset input (check active-low aliases before active-high; exact 1-bit input)
    if let Some(i) = find_exact_width(
        &["rst_n", "reset_n", "rstn", "resetn", "areset_n", "arst_n", "nrst", "nreset", "rst_ni", "i_rst_n", "rst_b"],
        is_in,
        1,
        &claimed,
    ) {
        claimed.insert(i);
        push_binding(&mut bindings, "rst_n", &fmt_port(&ports[i].name));
    } else if let Some(i) = find_exact_width(
        &["rst", "reset", "sys_rst", "rst_i", "i_rst", "arst", "srst", "rst_in"],
        is_in,
        1,
        &claimed,
    ) {
        claimed.insert(i);
        push_binding(&mut bindings, "rst", &fmt_port(&ports[i].name));
    }

    // 4. Switches & buttons (only when present on panel AND statically known width fits `1..=panel_width`)
    if !layout.switches.is_empty() {
        if let Some(i) = find_exact_name(&["sw", "switches", "sw_i", "i_sw", "sw_in"], is_in, &claimed) {
            match ports[i].width_info() {
                chip_planner::PortWidth::Unresolved => {
                    warnings.push(format!(
                        "Port '{}' has an unresolved parameterized width; left unbound.",
                        ports[i].name
                    ));
                }
                _ => match port_exact_width(&ports[i]) {
                    Some(w) if w >= 1 && w <= layout.switches.len() => {
                        claimed.insert(i);
                        widths.insert("sw".into(), w);
                        push_binding(&mut bindings, "sw", &fmt_port(&ports[i].name));
                    }
                    other => {
                        let w = other.map_or_else(|| "oversized".to_string(), |n| format!("{n} bits"));
                        warnings.push(format!(
                            "Port '{}' ({w}) is wider than this panel's {} switches; left unbound.",
                            ports[i].name,
                            layout.switches.len()
                        ));
                    }
                },
            }
        }
    }
    if !layout.buttons.is_empty() {
        if let Some(i) = find_exact_name(
            &["btn", "btns", "button", "buttons", "btn_i", "i_btn", "btn_in", "key", "keys"],
            is_in,
            &claimed,
        ) {
            match ports[i].width_info() {
                chip_planner::PortWidth::Unresolved => {
                    warnings.push(format!(
                        "Port '{}' has an unresolved parameterized width; left unbound.",
                        ports[i].name
                    ));
                }
                _ => match port_exact_width(&ports[i]) {
                    Some(w) if w >= 1 && w <= layout.buttons.len() => {
                        claimed.insert(i);
                        widths.insert("btn".into(), w);
                        push_binding(&mut bindings, "btn", &fmt_port(&ports[i].name));
                    }
                    other => {
                        let w = other.map_or_else(|| "oversized".to_string(), |n| format!("{n} bits"));
                        warnings.push(format!(
                            "Port '{}' ({w}) is wider than this panel's {} buttons; left unbound.",
                            ports[i].name,
                            layout.buttons.len()
                        ));
                    }
                },
            }
        }
    }

    // 5. LEDs (must be `Out` and statically known width fits `1..=layout.leds.len()`)
    if !layout.leds.is_empty() {
        if let Some(i) = find_exact_name(&["led", "leds", "led_o", "o_led", "led_out", "lights"], is_out, &claimed) {
            match ports[i].width_info() {
                chip_planner::PortWidth::Unresolved => {
                    warnings.push(format!(
                        "Port '{}' has an unresolved parameterized width; left unbound.",
                        ports[i].name
                    ));
                }
                _ => match port_exact_width(&ports[i]) {
                    Some(w) if w >= 1 && w <= layout.leds.len() => {
                        claimed.insert(i);
                        widths.insert("led".into(), w);
                        push_binding(&mut bindings, "led", &fmt_port(&ports[i].name));
                    }
                    other => {
                        let w = other.map_or_else(|| "oversized".to_string(), |n| format!("{n} bits"));
                        warnings.push(format!(
                            "Port '{}' ({w}) is wider than this panel's {} LEDs; left unbound.",
                            ports[i].name,
                            layout.leds.len()
                        ));
                    }
                },
            }
        } else if let Some(i) = find_exact_name(&["q"], is_out, &claimed) {
            if let Some(w) = port_exact_width(&ports[i]) {
                if w >= 1 && w <= layout.leds.len() {
                    claimed.insert(i);
                    widths.insert("led".into(), w);
                    push_binding(&mut bindings, "led", &fmt_port(&ports[i].name));
                }
            }
        }
    }

    // 6. Seven-segment display (both `an` and `seg` must be `Out` with exact panel widths)
    if !layout.anodes.is_empty() && !layout.segments.is_empty() {
        let an_idx = find_exact_width(
            &["an", "an_n", "anode", "anodes", "dig", "digit", "an_o"],
            is_out,
            layout.anodes.len(),
            &claimed,
        );
        let seg_idx = find_exact_width(
            &["seg", "segs", "seg_n", "sseg", "seven_seg", "seg_o"],
            is_out,
            layout.segments.len(),
            &claimed,
        );
        if let (Some(ai), Some(si)) = (an_idx, seg_idx) {
            if ai != si {
                claimed.insert(ai);
                claimed.insert(si);
                push_binding(&mut bindings, "an", &fmt_port(&ports[ai].name));
                push_binding(&mut bindings, "seg", &fmt_port(&ports[si].name));
            }
        }
    }

    // 7. UART TX / RX (strict 1-bit direction match)
    if let Some(i) = find_exact_width(
        &["uart_tx", "tx", "txd", "uart_txd", "uart_tx_o", "o_uart_tx", "tx_o"],
        is_out,
        1,
        &claimed,
    ) {
        claimed.insert(i);
        push_binding(&mut bindings, "uart_tx", &fmt_port(&ports[i].name));
    }
    if let Some(i) = find_exact_width(
        &["uart_rx", "rx", "rxd", "uart_rxd", "uart_rx_i", "i_uart_rx", "rx_i"],
        is_in,
        1,
        &claimed,
    ) {
        claimed.insert(i);
        push_binding(&mut bindings, "uart_rx", &fmt_port(&ports[i].name));
    }

    // 8. Expansion GPIO (panel wires are fixed 8-bit buses; require exact 8-bit DUT ports)
    if let Some(i) = find_exact_name(&["gpio_in", "i_gpio", "gpio_i"], is_in, &claimed) {
        match port_exact_width(&ports[i]) {
            Some(8) => {
                claimed.insert(i);
                push_binding(&mut bindings, "gpio_in", &fmt_port(&ports[i].name));
            }
            Some(w) => {
                warnings.push(format!(
                    "Port '{}' ({w} bits) does not match the 8-bit gpio_in panel bus; left unbound.",
                    ports[i].name
                ));
            }
            None => {
                warnings.push(format!(
                    "Port '{}' has an unresolved parameterized width; left unbound.",
                    ports[i].name
                ));
            }
        }
    }
    if let Some(i) = find_exact_name(&["gpio_out", "o_gpio", "gpio_o"], is_out, &claimed) {
        match port_exact_width(&ports[i]) {
            Some(8) => {
                claimed.insert(i);
                push_binding(&mut bindings, "gpio_out", &fmt_port(&ports[i].name));
            }
            Some(w) => {
                warnings.push(format!(
                    "Port '{}' ({w} bits) does not match the 8-bit gpio_out panel bus; left unbound.",
                    ports[i].name
                ));
            }
            None => {
                warnings.push(format!(
                    "Port '{}' has an unresolved parameterized width; left unbound.",
                    ports[i].name
                ));
            }
        }
    }

    // 9. Complete peripheral groups with strict DUT-side direction and exact width checks
    // matching `lib/sim/panel.sv` (`ff_spi_loop`, `ff_i2c_target`, `ff_panel_ram`, `ff_video_sink`).
    type SigSpec = (&'static str, fn(PortDir) -> bool, usize);
    let peripheral_groups: &[&[SigSpec]] = &[
        &[
            ("spi_cs_n", is_out, 1),
            ("spi_sck", is_out, 1),
            ("spi_mosi", is_out, 1),
            ("spi_miso", is_in, 1),
        ],
        &[("scl", is_scl_dir, 1), ("sda", is_inout, 1)],
        &[
            ("ram_we", is_out, 1),
            ("ram_addr", is_out, 8),
            ("ram_din", is_out, 8),
            ("ram_dout", is_in, 8),
        ],
        &[
            ("video_valid", is_out, 1),
            ("video_sof", is_out, 1),
            ("video_rgb", is_out, 8),
        ],
    ];
    for group in peripheral_groups {
        let mut matched: Vec<(&str, usize)> = Vec::new();
        let mut temp_claimed = claimed.clone();
        for &(sig, dir_ok, width) in *group {
            if let Some(i) = find_exact_width(&[sig], dir_ok, width, &temp_claimed) {
                temp_claimed.insert(i);
                matched.push((sig, i));
            }
        }
        if matched.len() == group.len() {
            for (sig, i) in matched {
                claimed.insert(i);
                push_binding(&mut bindings, sig, &fmt_port(&ports[i].name));
            }
        }
    }

    // 10. Warn about any remaining unbound DUT inputs/inouts (such as unrecognized resets or enables).
    let unbound_inputs: Vec<String> = ports
        .iter()
        .enumerate()
        .filter(|(i, p)| !claimed.contains(i) && matches!(p.dir, PortDir::In | PortDir::InOut))
        .map(|(_, p)| p.name.clone())
        .collect();
    if !unbound_inputs.is_empty() {
        let noun = if unbound_inputs.len() == 1 { "input" } else { "inputs" };
        warnings.push(format!(
            "Unbound DUT {noun}: {} (driven X unless mapped below).",
            unbound_inputs.join(", ")
        ));
    }

    AutoMatchResult {
        ports: bindings.join(" "),
        widths,
        warnings,
    }
}

impl Adapter {
    pub fn is_vhdl(path: &Path) -> bool {
        path.extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("vhdl") || e.eq_ignore_ascii_case("vhd"))
    }
}

impl VirtualFpga {
    /// Preloads Virtual FPGA with the active project's top module, source dependencies, dirty
    /// overlays, matching virtual board preset, and auto-matched port bindings. If the user has
    /// unsaved scratch edits in Virtual FPGA, preserves them and prompts before replacing.
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn load_project_design(
        &mut self,
        project_dir: &Path,
        top_file: &Path,
        top_text: String,
        top_module: &chip_planner::HdlModule,
        dep_files: Vec<PathBuf>,
        dep_snapshots: std::collections::BTreeMap<PathBuf, String>,
        overlays: std::collections::BTreeMap<PathBuf, String>,
        data_snapshots: std::collections::BTreeMap<PathBuf, Vec<u8>>,
        header_snapshots: std::collections::BTreeMap<PathBuf, String>,
        header_include_dirs: Vec<PathBuf>,
        board: Option<workspace::BoardPreset>,
        freq_mhz: f64,
    ) {
        let req = ProjectVirtualLoad {
            project_dir: project_dir.to_path_buf(),
            top_file: top_file.to_path_buf(),
            top_text,
            top_module: top_module.clone(),
            dep_files,
            dep_snapshots,
            overlays,
            data_snapshots,
            header_snapshots,
            header_include_dirs,
            board,
            freq_mhz,
        };
        let target_id = req.board.map_or("generic", |b| b.id);
        let has_dirty_scratch = self.has_scratch_edits()
            || self.edits.get(target_id).is_some_and(|(_, _, _, dirty)| *dirty);
        if has_dirty_scratch {
            self.pending_load = Some(PendingVirtualLoad::Project(Box::new(req)));
            self.open = true;
        } else {
            self.apply_project_load(req);
        }
    }

    /// Opens Virtual FPGA on the clean default demo for `board` (used when no project or no HDL
    /// top module exists). Preserves unsaved scratch edits behind a confirmation banner.
    pub(crate) fn open_demo(&mut self, board: Option<workspace::BoardPreset>) {
        let target_id = board.map_or("generic", |b| b.id);
        let has_dirty_scratch = self.has_scratch_edits()
            || self.edits.get(target_id).is_some_and(|(_, _, _, dirty)| *dirty);
        if has_dirty_scratch {
            self.pending_load = Some(PendingVirtualLoad::Demo(board));
            self.open = true;
        } else {
            self.apply_demo_load(board);
        }
    }

    pub(super) fn apply_pending_load(&mut self, pending: PendingVirtualLoad) {
        match pending {
            PendingVirtualLoad::Project(req) => self.apply_project_load(*req),
            PendingVirtualLoad::Demo(board) => self.apply_demo_load(board),
        }
    }

    fn apply_demo_load(&mut self, board: Option<workspace::BoardPreset>) {
        self.reset();
        self.layout = Panel::new(board);
        self.edits.remove(self.layout.id());
        self.search.clear();
        self.adapter = Adapter::default();
        self.starter = false;
        self.source = self.layout.demo();
        self.sw = 0;
        self.gpio = 0;
        self.scratch_dirty = false;
        self.pending_load = None;
        self.open = true;
    }

    fn apply_project_load(&mut self, req: ProjectVirtualLoad) {
        self.reset();
        self.layout = Panel::new(req.board);
        self.edits.remove(self.layout.id());
        self.search.clear();
        let vhdl = Adapter::is_vhdl(&req.top_file);
        let top_name = if vhdl {
            req.top_module.name.to_ascii_lowercase()
        } else {
            req.top_module.name.clone()
        };
        let matched = auto_match_ports(&req.top_module.ports, &self.layout, vhdl);
        let hz = if req.freq_mhz.is_finite() && req.freq_mhz > 0.0 {
            req.freq_mhz * 1e6
        } else {
            self.layout.mhz() * 1e6
        };
        let divider = (hz / 115200.0).round().clamp(4.0, 100_000.0) as u32;
        self.adapter = Adapter {
            custom: true,
            vhdl,
            top: top_name,
            ports: matched.ports,
            divider,
            files: req.dep_files,
            idle: Vec::new(),
            widths: matched.widths,
            project_dir: Some(req.project_dir),
            overlays: req.overlays,
            dep_snapshots: req.dep_snapshots,
            isolated_snapshot: true,
            data_snapshots: req.data_snapshots,
            header_snapshots: req.header_snapshots,
            header_include_dirs: req.header_include_dirs,
            warnings: matched.warnings,
            system: None,
        };
        self.starter = false;
        self.source = req.top_text;
        self.sw = 0;
        self.gpio = 0;
        self.scratch_dirty = false;
        self.pending_load = None;
        self.open = true;
    }

    pub(super) fn load_top(&mut self, path: &Path, text: String) {
        self.reset();
        self.scratch_dirty = false;
        self.pending_load = None;
        self.adapter = Adapter::default();
        self.adapter.vhdl = Adapter::is_vhdl(path);
        self.starter = false;
        if self.adapter.vhdl {
            let name = text
                .lines()
                .find_map(|line| {
                    let mut parts = line.split_ascii_whitespace();
                    if parts.next()?.eq_ignore_ascii_case("entity") {
                        parts.next()
                    } else {
                        None
                    }
                })
                .unwrap_or_default();
            self.adapter
                .use_top(&name.to_ascii_lowercase(), &self.layout);
            if text.contains("-- Target:") {
                if text.contains("uart_tx") {
                    self.adapter.ports += " uart_tx";
                }
                let helper = path.with_file_name("fpgaflow_ibufds.v");
                if text.contains("component fpgaflow_ibufds") && helper.is_file() {
                    self.adapter.files.push(helper);
                }
            }
        } else if let Some(top) = Self::project_top(&text) {
            if text.contains("// Target:") || top == "demo" {
                self.starter = true;
                if text.contains("picorv32 #(") && text.contains("boot_image program_rom") {
                    for file in ["picorv32.v", "boot_image.v"] {
                        let extra = path.with_file_name(file);
                        if extra.is_file() {
                            self.adapter.files.push(extra);
                        }
                    }
                }
                let helper = path.with_file_name("ff_scope.v");
                if text.contains("ff_scope #(") && helper.is_file() {
                    self.adapter.files.push(helper);
                }
            } else if top != "virtual_top" {
                self.adapter.use_top(top, &self.layout);
            }
        }
        self.source = text;
    }

    pub(super) fn instruments(&mut self, ui: &mut egui::Ui) {
        if let Some(scope) = &self.scope {
            ui.label(theme::strong(scope.user));
        } else if self.adapter.maps("uart_rx") {
            ui.horizontal_wrapped(|ui| {
                ui.label(theme::strong("UART RX"));
                ui.add(egui::DragValue::new(&mut self.tx_byte).range(0..=255));
                ui.monospace(format!("0x{:02X}", self.tx_byte));
                if ui
                    .add_enabled(!self.send, egui::Button::new("Send byte"))
                    .clicked()
                {
                    self.send = true;
                    if !self.run {
                        self.step = true;
                    }
                }
                ui.label(theme::small(format!(
                    "8N1 · allow {} cycles",
                    self.adapter.divider * 10 + 1
                )));
            });
        }
        if self.adapter.maps("gpio_in") {
            ui.horizontal_wrapped(|ui| {
                ui.label(theme::strong("Expansion input"));
                for bit in (0..8).rev() {
                    if ui
                        .selectable_label(self.gpio & (1 << bit) != 0, bit.to_string())
                        .clicked()
                    {
                        self.gpio ^= 1 << bit;
                    }
                }
                ui.monospace(format!("0x{:02X}", self.gpio));
            });
        }
        if !self.bus.is_empty() {
            ui.horizontal(|ui| {
                ui.label(theme::strong("Bus activity"));
                if ui.small_button("Clear log").clicked() {
                    self.bus.clear();
                }
            });
            egui::ScrollArea::vertical()
                .max_height(76.)
                .id_salt("virtual_bus")
                .stick_to_bottom(true)
                .show(ui, |ui| {
                    for text in &self.bus {
                        ui.monospace(text);
                    }
                });
        }
        if let Some(texture) = &self.video {
            ui.image((texture.id(), egui::vec2(256., 192.)));
        }
    }

    pub(super) fn connections(&mut self, ui: &mut egui::Ui) {
        let mut changed = false;
        if !self.adapter.vhdl {
            ui.horizontal_wrapped(|ui| {
                ui.label(theme::muted("Connect"));
                if ui
                    .selectable_label(!self.adapter.custom && !self.starter, "Panel demo")
                    .clicked()
                {
                    self.adapter.custom = false;
                    self.starter = false;
                    changed = true;
                }
                if ui
                    .selectable_label(self.starter, "Generated project")
                    .clicked()
                {
                    self.adapter.custom = false;
                    self.starter = true;
                    changed = true;
                }
                if ui
                    .selectable_label(self.adapter.custom, "Custom ports")
                    .clicked()
                    && !self.adapter.custom
                {
                    if self.adapter.top.is_empty() {
                        self.adapter
                            .use_top(Self::project_top(&self.source).unwrap_or(""), &self.layout);
                        if self.adapter.top == "virtual_top" {
                            self.adapter.ports = self
                                .layout
                                .ports()
                                .iter()
                                .map(|(k, _, _)| *k)
                                .collect::<Vec<_>>()
                                .join(" ");
                        }
                    }
                    self.adapter.custom = true;
                    self.starter = false;
                    changed = true;
                }
            });
        }
        if self.adapter.custom {
            ui.horizontal_wrapped(|ui| {
                ui.label(if self.adapter.vhdl {
                    "VHDL entity"
                } else {
                    "Top module"
                });
                // Fixed ids keep the keyboard when an edit changes the rows above.
                let top = egui::TextEdit::singleline(&mut self.adapter.top).id_salt("virtual_top");
                if ui.add(top).changed() {
                    self.adapter.widths.clear();
                    changed = true;
                }
                if self.adapter.maps("uart_rx") || self.adapter.maps("uart_tx") {
                    ui.label("UART clocks/bit");
                    changed |= ui
                        .add(egui::DragValue::new(&mut self.adapter.divider).range(4..=100000))
                        .changed();
                }
            });
            ui.label(theme::small("Use panel=port or just the shared name. Example  clk=sys_clk rst_n=reset_n led=lights"));
            if ui
                .add(
                    egui::TextEdit::multiline(&mut self.adapter.ports)
                        .id_salt("virtual_ports")
                        .code_editor()
                        .desired_rows(2)
                        .desired_width(f32::INFINITY),
                )
                .changed()
            {
                self.adapter.widths.clear();
                self.adapter.warnings.clear();
                changed = true;
            }
            ui.horizontal_wrapped(|ui| {
                ui.label("Add");
                for (label, group) in GROUPS.iter().copied().chain([
                    ("RX", "uart_rx"),
                    ("TX", "uart_tx"),
                    ("GPIO", "gpio_in gpio_out"),
                ]) {
                    if ui.small_button(label).on_hover_text(group).clicked() {
                        for port in group.split_whitespace() {
                            if !self.adapter.maps(port) {
                                self.adapter.ports.push(' ');
                                self.adapter.ports.push_str(port);
                                changed = true;
                            }
                        }
                    }
                }
            });
            if let Err(e) = self.adapter.instance(&self.layout) {
                ui.colored_label(pal().warning, e);
            }
            for w in &self.adapter.warnings {
                ui.colored_label(pal().warning, w);
            }
        }
        ui.horizontal_wrapped(|ui| {
            if ui.small_button("Add source files").clicked() {
                if let Some(paths) = rfd::FileDialog::new()
                    .add_filter("HDL", &["v", "sv", "vh", "svh", "vhdl", "vhd"])
                    .pick_files()
                {
                    for path in paths {
                        if !self.adapter.files.contains(&path) {
                            self.adapter.files.push(path);
                            changed = true;
                        }
                    }
                }
            }
            let mut remove = None;
            for (i, p) in self.adapter.files.iter().enumerate() {
                if ui
                    .small_button(format!(
                        "{}  ×",
                        p.file_name().unwrap_or_default().to_string_lossy()
                    ))
                    .on_hover_text(format!("Remove {}", p.display()))
                    .clicked()
                {
                    remove = Some(i);
                }
            }
            if let Some(i) = remove {
                self.adapter.files.remove(i);
                changed = true;
            }
        });
        if changed {
            self.scratch_dirty = true;
            self.reset();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn root() -> &'static Path {
        Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()
    }

    #[test]
    fn validate_ports_before_invoking_tools() {
        let panel = Panel::new(None);
        let mut a = Adapter::default();
        a.use_top("my_dut", &panel);
        for invalid in [
            "clk=clk);",
            "clk clk=other",
            "clk led=clk",
            "clk spi_cs_n",
            "clk scl",
            "clk an seg",
            "clk foo",
            "rst",
        ] {
            a.ports = invalid.into();
            assert!(a.instance(&panel).is_err(), "{invalid}");
        }
        a.ports = "clk=clock rst_n=reset led=lights".into();
        assert!(a.instance(&panel).unwrap().contains(".reset(~rst)"));
        a.top = "bad name".into();
        assert!(a.instance(&panel).is_err());
    }

    #[test]
    fn auto_match_ports_and_narrow_widths_generate_valid_instances() {
        let basys3 = workspace::BOARD_PRESETS.iter().find(|b| b.id == "basys3").unwrap();
        let panel = Panel::new(Some(*basys3));
        let src = r#"module my_app(
            input wire sys_clk,
            input wire reset_n,
            input wire [15:0] switches,
            input wire [4:0] buttons,
            output wire [15:0] leds,
            output wire [3:0] an,
            output wire [6:0] seg,
            output wire tx,
            input wire rx
        );
        endmodule"#;
        let top = &chip_planner::parse_verilog_modules(src)[0];
        let matched = auto_match_ports(&top.ports, &panel, false);
        assert!(matched.warnings.is_empty(), "{:?}", matched.warnings);
        for expected in [
            "clk=sys_clk",
            "rst_n=reset_n",
            "sw=switches",
            "btn=buttons",
            "led=leds",
            "an",
            "seg",
            "uart_tx=tx",
            "uart_rx=rx",
        ] {
            assert!(
                matched.ports.split_whitespace().any(|tok| tok == expected),
                "missing {expected} in {:?}",
                matched.ports
            );
        }
        let a = Adapter {
            custom: true,
            top: top.name.clone(),
            ports: matched.ports,
            divider: 868,
            widths: matched.widths,
            ..Default::default()
        };
        let inst = a.instance(&panel).expect("valid Basys 3 instance");
        assert!(inst.contains(".sys_clk(clk)") && inst.contains(".reset_n(~rst)"), "{inst}");

        // Orphan `seg` without `an` must NOT be bound (would fail Display group validation).
        let orphan_src = "module partial(input clk, output [6:0] seg, output [3:0] led); endmodule";
        let partial = &chip_planner::parse_verilog_modules(orphan_src)[0];
        let p_matched = auto_match_ports(&partial.ports, &panel, false);
        assert!(!p_matched.ports.contains("seg"), "{}", p_matched.ports);
        let generic = Panel::new(None);
        let a_narrow = Adapter {
            custom: true,
            top: "partial".into(),
            ports: p_matched.ports,
            widths: p_matched.widths,
            ..Default::default()
        };
        let narrow_inst = a_narrow.instance(&generic).expect("narrow led on generic panel");
        assert!(narrow_inst.contains("assign led[7:4] = 4'b0000;"), "{narrow_inst}");
        assert!(narrow_inst.contains(".led(led[3:0])"), "{narrow_inst}");

        // VHDL differential-clock entity lowercases names and enables IBUFDS in bench.
        let kc705 = workspace::BOARD_PRESETS.iter().find(|b| b.id == "kc705").unwrap();
        let kc_panel = Panel::new(Some(*kc705));
        let vhdl = "entity Demo_Top is port (CLK, CLK_N : in std_logic; LED : out std_logic_vector(7 downto 0); UART_TX : out std_logic); end entity;";
        let ent = &chip_planner::parse_vhdl_entities(vhdl)[0];
        let v_matched = auto_match_ports(&ent.ports, &kc_panel, true);
        assert_eq!(v_matched.ports, "clk clk_n led uart_tx");
        assert!(v_matched.warnings.is_empty(), "{:?}", v_matched.warnings);
        let a_vhdl = Adapter {
            custom: true,
            vhdl: true,
            top: ent.name.to_ascii_lowercase(),
            ports: v_matched.ports,
            divider: 1736,
            widths: v_matched.widths,
            ..Default::default()
        };
        let bench = a_vhdl.bench(&kc_panel, false).expect("valid VHDL diff-clk bench");
        assert!(bench.contains("demo_top dut(") && bench.contains(".clk_n(~clk)") && bench.contains("module IBUFDS"), "{bench}");
    }

    #[test]
    fn auto_match_ports_rejects_false_clocks_inverted_spi_oversized_buses_narrow_gpio_and_warns_unmatched_inputs() {
        let generic = Panel::new(None); // 8 LEDs, 8 switches, 2 buttons

        // 1. Never match clk_enable / clock_valid / clk_div as primary clock; warn on unbound inputs.
        let bad_clk = "module m(input clk_enable, input clock_valid, input clk_div, output [7:0] led); endmodule";
        let m = &chip_planner::parse_verilog_modules(bad_clk)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert!(!res.ports.contains("clk"), "must not bind enable/valid/div as clk: {}", res.ports);
        assert!(
            res.warnings.iter().any(|w| w.contains("clk_enable") && w.contains("clock_valid") && w.contains("clk_div")),
            "{:?}",
            res.warnings
        );

        // 2. Inverted SPI slave roles (spi_sck input, spi_miso output) must NOT be bound to ff_spi_loop.
        let spi_slave = "module s(input clk, input spi_cs_n, input spi_sck, input spi_mosi, output spi_miso); endmodule";
        let m = &chip_planner::parse_verilog_modules(spi_slave)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert_eq!(res.ports, "clk", "inverted SPI slave must not bind: {}", res.ports);
        assert!(res.warnings.iter().any(|w| w.contains("spi_sck")), "{:?}", res.warnings);

        // Valid SPI controller roles bind cleanly.
        let spi_ctrl = "module c(input clk, output spi_cs_n, output spi_sck, output spi_mosi, input spi_miso); endmodule";
        let m = &chip_planner::parse_verilog_modules(spi_ctrl)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert_eq!(res.ports, "clk spi_cs_n spi_sck spi_mosi spi_miso");
        assert!(res.warnings.is_empty(), "{:?}", res.warnings);

        // 3. Oversized sw/btn/led buses and narrow 4-bit GPIO must NOT be bound silently.
        let bad_widths = "module w(input clk, input [15:0] sw, input [3:0] btn, output [15:0] led, input [3:0] gpio_in, output [3:0] gpio_out, input my_por_rst); endmodule";
        let m = &chip_planner::parse_verilog_modules(bad_widths)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert_eq!(res.ports, "clk", "oversized/narrow incompatible buses must stay unbound: {}", res.ports);
        for needle in ["sw", "btn", "led", "gpio_in", "gpio_out", "my_por_rst"] {
            assert!(
                res.warnings.iter().any(|w| w.contains(needle)),
                "expected warning mentioning {needle}: {:?}",
                res.warnings
            );
        }

        // 4. Unambiguous differential clock pair requires matching stem (clk_50m must not pair with aux_clk_n).
        let diff_bad = "module d(input clk_50m, input aux_clk_n, output [7:0] led); endmodule";
        let m = &chip_planner::parse_verilog_modules(diff_bad)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert_eq!(res.ports, "clk=clk_50m led", "unrelated aux_clk_n must not pair: {}", res.ports);
        assert!(res.warnings.iter().any(|w| w.contains("aux_clk_n")), "{:?}", res.warnings);

        // 5. Wrong RAM/Video bus width (16-bit ram_addr) must not bind RAM group.
        let bad_ram = "module r(input clk, output ram_we, output [15:0] ram_addr, output [7:0] ram_din, input [7:0] ram_dout); endmodule";
        let m = &chip_planner::parse_verilog_modules(bad_ram)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert_eq!(res.ports, "clk", "16-bit ram_addr must not bind 8-bit ff_panel_ram: {}", res.ports);

        // 6. Oversized >1024-bit vectors and unresolved parameterized widths MUST NOT collapse to 1-bit scalars!
        let huge_clk = "module hc(input [2047:0] clk, input [2047:0] sw, output [2047:0] led); endmodule";
        let m = &chip_planner::parse_verilog_modules(huge_clk)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert!(res.ports.is_empty(), "[2047:0] clk/sw/led must never bind: {:?}", res.ports);
        for needle in ["clk", "sw", "led", "2048"] {
            assert!(
                res.warnings.iter().any(|w| w.contains(needle)),
                "expected warning mentioning {needle}: {:?}",
                res.warnings
            );
        }

        let param_ports = "module pp(input clk, input [WIDTH-1:0] sw, output [WIDTH-1:0] led); endmodule";
        let m = &chip_planner::parse_verilog_modules(param_ports)[0];
        let res = auto_match_ports(&m.ports, &generic, false);
        assert_eq!(res.ports, "clk", "unresolved [WIDTH-1:0] sw/led must not bind: {:?}", res.ports);
        assert!(
            res.warnings.iter().any(|w| w.contains("sw") && w.contains("unresolved")),
            "{:?}",
            res.warnings
        );
        assert!(
            res.warnings.iter().any(|w| w.contains("led") && w.contains("unresolved")),
            "{:?}",
            res.warnings
        );
    }

    #[test]
    fn stage_session_files_overlays_child_includes_memory_and_orders_vhdl() {
        let dir = std::env::temp_dir().join(format!("ff_vfpga_stage_{}", std::process::id()));
        let stage = std::env::temp_dir().join(format!("ff_vfpga_stage_out_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&stage);
        fs::create_dir_all(dir.join("rtl")).unwrap();
        fs::create_dir_all(&stage).unwrap();

        let disk_sub = dir.join("rtl").join("sub.v");
        fs::write(&disk_sub, "module sub(output [7:0] y); assign y = 8'h11; endmodule\n").unwrap();
        fs::write(dir.join("defs.vh"), "`define VAL 8'h11\n").unwrap();
        fs::write(dir.join("rom.hex"), "11\n").unwrap();

        let mut overlays = std::collections::BTreeMap::new();
        overlays.insert(PathBuf::from("rtl/sub.v"), "module sub(output [7:0] y); assign y = 8'hA5; endmodule\n".into());
        overlays.insert(PathBuf::from("defs.vh"), "`define VAL 8'h5A\n".into());
        overlays.insert(PathBuf::from("rom.hex"), "A5\n".into());

        let adapter = Adapter {
            custom: true,
            top: "top".into(),
            ports: "clk led".into(),
            files: vec![disk_sub.clone()],
            project_dir: Some(dir.clone()),
            overlays,
            ..Default::default()
        };
        let staged = stage_session_files(
            &stage,
            "module top(input clk, output [7:0] led); sub u(.y(led)); endmodule\n",
            "module fpgaflow_panel; endmodule\n",
            &adapter,
        )
        .unwrap();

        // Child module resolves to the dirty overlay copy, NOT stale disk sub.v.
        assert_eq!(staged.verilog_files.len(), 1);
        assert!(staged.verilog_files[0].starts_with(stage.join("overlay")), "{:?}", staged.verilog_files);
        assert!(fs::read_to_string(&staged.verilog_files[0]).unwrap().contains("8'hA5"));
        // Dirty header overlay sits in overlay/ which precedes project_dir in include_dirs.
        assert_eq!(staged.include_dirs[0], stage.join("overlay"));
        assert!(fs::read_to_string(stage.join("overlay").join("defs.vh")).unwrap().contains("8'h5A"));
        // Dirty memory file overwrote disk copy directly in staging root.
        assert_eq!(fs::read_to_string(stage.join("rom.hex")).unwrap(), "A5\n");

        // Missing dependency file surfaces a clear error.
        let mut missing = adapter.clone();
        missing.files.push(dir.join("does_not_exist.v"));
        let err = stage_session_files(&stage, "", "", &missing).err().unwrap();
        assert!(err.contains("Missing source file"), "{err}");

        // VHDL staging places memory files BEFORE GHDL and orders packages before dependent entities.
        let vhdl_stage = std::env::temp_dir().join(format!("ff_vfpga_stage_vhdl_{}", std::process::id()));
        let _ = fs::remove_dir_all(&vhdl_stage);
        fs::create_dir_all(&vhdl_stage).unwrap();
        let user_vhd = dir.join("a_user.vhd");
        let pkg_vhd = dir.join("z_pkg.vhd");
        fs::write(&user_vhd, "library ieee; use work.my_pkg.all; entity sub_u is end entity;\n").unwrap();
        fs::write(&pkg_vhd, "package my_pkg is constant C : integer := 1; end package;\n").unwrap();
        let vhdl_adapter = Adapter {
            custom: true,
            vhdl: true,
            top: "top_v".into(),
            ports: "clk led".into(),
            files: vec![user_vhd.clone(), pkg_vhd.clone()],
            project_dir: Some(dir.clone()),
            ..Default::default()
        };
        let v_staged = stage_session_files(
            &vhdl_stage,
            "library ieee; use work.my_pkg.all; entity top_v is end entity;\n",
            "module fpgaflow_panel; endmodule\n",
            &vhdl_adapter,
        )
        .unwrap();
        assert!(vhdl_stage.join("rom.hex").is_file(), "memory file must be staged before GHDL runs");
        let pos_pkg = v_staged.vhdl_files.iter().position(|p| p == &pkg_vhd).unwrap();
        let pos_user = v_staged.vhdl_files.iter().position(|p| p == &user_vhd).unwrap();
        assert!(pos_pkg < pos_user, "z_pkg.vhd must precede a_user.vhd in topological order: {:?}", v_staged.vhdl_files);

        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&stage);
        let _ = fs::remove_dir_all(&vhdl_stage);
    }

    #[test]
    fn dirty_child_module_overlay_changes_virtual_fpga_simulation_output() {
        // Locate Icarus either via repo toolchain (main checkout or worktree) or PATH.
        let candidate_roots = [
            root().to_path_buf(),
            root().parent().and_then(Path::parent).and_then(Path::parent).map(Path::to_path_buf).unwrap_or_default(),
        ];
        let Some(sim_root) = candidate_roots.iter().find(|r| {
            let tc = engine::NativeToolchain::detect(r);
            engine::panel_simulator(tc.as_ref(), "iverilog").is_some()
                && engine::panel_simulator(tc.as_ref(), "vvp").is_some()
        }) else {
            return;
        };

        let dir = std::env::temp_dir().join(format!("ff_vfpga_child_sim_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let top_file = dir.join("top.v");
        let sub_file = dir.join("sub.v");
        let top_src = "module top(input wire clk, output wire [7:0] led); sub u0(.y(led)); endmodule\n";
        fs::write(&top_file, top_src).unwrap();
        fs::write(&sub_file, "module sub(output wire [7:0] y); assign y = 8'b0000_1111; endmodule\n").unwrap();

        let top_mod = &chip_planner::parse_verilog_modules(top_src)[0];
        let run_leds = |dep_snaps: std::collections::BTreeMap<PathBuf, String>,
                        overlays: std::collections::BTreeMap<PathBuf, String>|
         -> [u8; 8] {
            let mut sim = VirtualFpga::default();
            sim.load_project_design(
                &dir,
                &top_file,
                top_src.into(),
                top_mod,
                vec![sub_file.clone()],
                dep_snaps,
                overlays,
                std::collections::BTreeMap::new(),
                std::collections::BTreeMap::new(),
                Vec::new(),
                None,
                100.0,
            );
            let mut session = sim.test_compile_session(sim_root).unwrap();
            session.step(1, 0, 0).unwrap();
            let frame = session.replies.recv_timeout(Duration::from_secs(5)).unwrap();
            frame[8..16].try_into().unwrap()
        };

        // Clean disk sub.v drives 0x0F; snapshotted clean sub.v stays coherent even if disk later changes!
        let mut clean_snap = std::collections::BTreeMap::new();
        clean_snap.insert(sub_file.clone(), fs::read_to_string(&sub_file).unwrap());
        fs::write(&sub_file, "module sub(output wire [7:0] y); assign y = 8'b1111_0000; endmodule\n").unwrap();
        assert_eq!(
            &run_leds(clean_snap, std::collections::BTreeMap::new()),
            b"00001111",
            "preload-time clean snapshot must not drift when disk sub.v changes mid-session"
        );
        // Restore disk to 0x0F for dirty overlay test.
        fs::write(&sub_file, "module sub(output wire [7:0] y); assign y = 8'b0000_1111; endmodule\n").unwrap();

        // Unsaved dirty edit in sub.v (NOT written to disk!) changes simulated LED output to 0xA5.
        let mut dirty = std::collections::BTreeMap::new();
        dirty.insert(
            PathBuf::from("sub.v"),
            "module sub(output wire [7:0] y); assign y = 8'b1010_0101; endmodule\n".into(),
        );
        assert_eq!(&run_leds(std::collections::BTreeMap::new(), dirty), b"10100101");
        assert!(fs::read_to_string(&sub_file).unwrap().contains("8'b0000_1111"));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    #[ignore = "requires Icarus"]
    fn interactive_bus_models() {
        let panel = Panel::new(None);
        let mut a = Adapter::default();
        a.use_top("client", &panel);
        a.divider = 8;
        a.ports="clk=sys_clk rst=reset uart_rx=rx uart_tx=tx led=lights spi_cs_n=cs_n spi_sck=sck spi_mosi=mosi spi_miso=miso scl sda ram_we ram_addr ram_din ram_dout gpio_in gpio_out video_valid video_sof video_rgb".into();
        let bench = a.bench(&panel, false).unwrap();
        let mut session = Session::compile(
            root(),
            include_str!("../../../tests/virtual/panel_client.sv"),
            &bench,
            &a,
        )
        .unwrap();
        session.drive(1, 0, 0, 0x96, Some(0x5a)).unwrap();
        session
            .replies
            .recv_timeout(Duration::from_secs(5))
            .unwrap();
        session.drive(4000, 0, 0, 0x96, Some(0x57)).unwrap();
        let frame = session.replies.recv_timeout(Duration::from_secs(5));
        let bus = session.bus.try_iter().collect::<Vec<_>>().join("\n");
        eprintln!("{bus}");
        assert_eq!(bus.matches("UART busy").count(), 1);
        assert_eq!(&frame.unwrap()[8..16], b"10010110");
        for msg in [
            "UART busy",
            "UART framing error",
            "SPI aa",
            "SPI incomplete byte (7 bits)",
            "I2C NACK address 52",
            "I2C read [ff] de",
            "I2C read [00] ad",
            "RAM unknown",
            "GPIO 69",
            "Video short frame",
        ] {
            assert!(bus.contains(msg), "{msg}");
        }
        assert_eq!(session.serial.try_iter().collect::<Vec<_>>(), [0x5a]);
        let pixels = session.video.try_recv().unwrap();
        assert_eq!(pixels, (0..3072).map(|x| x as u8).collect::<Vec<_>>());
    }

    #[test]
    #[ignore = "requires Icarus"]
    fn run_riscv_on_virtual_board() {
        let board = workspace::BOARD_PRESETS
            .iter()
            .find(|b| b.id == "ice40hx8k")
            .unwrap();
        let mut sim = VirtualFpga::default();
        sim.select(Some(*board));
        let files = workspace::processor_project(board, "cpu_lab").unwrap();
        let path = std::env::temp_dir().join(format!("ff-processor-{}", std::process::id()));
        fs::create_dir(&path).unwrap();
        for (name, text) in &files {
            fs::write(path.join(name), text).unwrap();
        }
        sim.load_top(
            &path.join("cpu_lab.v"),
            fs::read_to_string(path.join("cpu_lab.v")).unwrap(),
        );
        assert_eq!(sim.adapter.files.len(), 2);
        let bench = sim.layout.instrument(
            VirtualFpga::project_top(&sim.source),
            sim.uart_enabled(),
            false,
        );
        let mut session = Session::compile(root(), &sim.source, &bench, &sim.adapter).unwrap();
        session.step(20000, 0, 0).unwrap();
        let frame = session
            .replies
            .recv_timeout(Duration::from_secs(12))
            .unwrap();
        assert_eq!(&frame[8..16], b"10100101");
        assert_eq!(
            session.serial.try_iter().collect::<Vec<_>>(),
            b"FPGAFlow\r\n"
        );
        for (name, _) in files {
            fs::remove_file(path.join(name)).unwrap();
        }
        fs::remove_dir(path).unwrap();
    }

    #[test]
    #[ignore = "requires Icarus"]
    fn scope_to_viewer() {
        let board = workspace::BOARD_PRESETS
            .iter()
            .find(|b| b.id == "icestick")
            .unwrap();
        let mut sim = VirtualFpga::default();
        sim.select(Some(*board));
        let files = fpgaflow_studio::scope::project(board, "lab").unwrap();
        let path = std::env::temp_dir().join(format!("ff-analyzer-{}", std::process::id()));
        fs::create_dir(&path).unwrap();
        for (name, text) in &files {
            fs::write(path.join(name), text).unwrap();
        }
        sim.load_top(
            &path.join("lab.v"),
            fs::read_to_string(path.join("lab.v")).unwrap(),
        );
        assert_eq!(sim.adapter.files, vec![path.join("ff_scope.v")]);
        let bench = sim.layout.instrument(
            VirtualFpga::project_top(&sim.source),
            sim.uart_enabled(),
            false,
        );
        let mut session = Session::compile(root(), &sim.source, &bench, &sim.adapter).unwrap();
        session.step(290000, 0, 0).unwrap();
        session
            .replies
            .recv_timeout(Duration::from_secs(15))
            .unwrap();
        let packet = session.serial.try_iter().collect::<Vec<_>>();
        let capture = path.join("test.ffs");
        fs::write(&capture, packet).unwrap();
        let trace = waveform::parse_vcd_file(&capture).unwrap();
        assert_eq!(trace.value_at(0, 0), "00010000");
        assert_eq!(trace.value_at(0, 64 * 83333), "01010000");
        assert_eq!(trace.value_at(1, 64 * 83333), "1");
        for (name, _) in files {
            fs::remove_file(path.join(name)).unwrap();
        }
        fs::remove_file(capture).unwrap();
        fs::remove_dir(path).unwrap();
    }

    #[test]
    #[ignore = "requires Icarus and GHDL"]
    fn vhdl_and_multi_file_panel() {
        let mut sim = VirtualFpga::default();
        let board = workspace::BOARD_PRESETS
            .iter()
            .find(|b| b.id == "kc705")
            .unwrap();
        sim.select(Some(*board));
        let files = workspace::generate_project_files(
            "example",
            &board.target(),
            workspace::ProjectTemplate::UartHello,
            workspace::ProjectLang::Vhdl,
        );
        let path = std::env::temp_dir().join(format!("ff-top-{}", std::process::id()));
        fs::create_dir(&path).unwrap();
        let helper = path.join("fpgaflow_ibufds.v");
        let file = |name: &str| files.iter().find(|(n, _)| n == name).unwrap().1.clone();
        fs::write(&helper, file("fpgaflow_ibufds.v")).unwrap();
        sim.load_top(&path.join("example.vhd"), file("example.vhd"));
        let bench = sim.adapter.bench(&sim.layout, false).unwrap();
        let result = Session::compile(root(), &sim.source, &bench, &sim.adapter);
        fs::remove_file(helper).unwrap();
        fs::remove_dir(path).unwrap();
        let mut session = result.unwrap();
        session.step(180000, 0, 0).unwrap();
        session
            .replies
            .recv_timeout(Duration::from_secs(10))
            .unwrap();
        assert_eq!(
            session.serial.try_iter().take(7).collect::<Vec<_>>(),
            b"Hello\r\n"
        );
    }
}
