// SPDX-License-Identifier: MPL-2.0
//! Debug builds: the normal pipeline, run on a copy of the design with the live analyzer attached.

use super::system_build::SystemRams;
use super::*;
use crate::core::ScopeBuild;
use crate::scope::instrument::{
    check_family, check_probes, can_join, elaborate_script, insert_script, serial, wrapper, Serial, Taken, Target,
    CORE_FILE, CORE_SOURCE, WRAPPER_FILE,
};
use crate::scope::settings::{hex, Settings, UartPins, DEPTHS};
use crate::scope::signals::{parse_design, Design, UserPort};
use std::fmt::Write;

/// The design with the analyzer attached, written to the build directory.
const DESIGN_FILE: &str = "scope.il";
const SIGNALS_FILE: &str = "scope_signals.json";
const LOG_FILE: &str = "scope.log";
const SIMULATION_FILE: &str = "scope_sim.v";

/// Returns whether Yosys accepted the script. Its errors are logged.
fn run_script<R: Fn()>(
    tc: &NativeToolchain, synth_exe: &Path, ctx: &Ctx<'_, R>, out_dir: &Path, script: &str,
) -> Result<bool, Stop> {
    let mut cmd = objective::synthesis_command(tc, synth_exe, out_dir);
    cmd.args(["-q", "-p", script]);
    let result = ctx.run(cmd, None)?;
    let _ = fs::write(out_dir.join(LOG_FILE), &result.output);
    if !result.success() {
        for line in error_lines(&result.output, 12) {
            ctx.log(format!("  {line}"));
        }
    }
    Ok(result.success())
}

/// Runs `work` in a temporary folder and explains its failure in one text.
fn in_scratch<T>(
    tag: &str, cancel: &AtomicBool, work: impl FnOnce(&Ctx<'_, &dyn Fn()>, &Path) -> Result<T, Stop>,
) -> Result<T, String> {
    let (tx, rx) = std::sync::mpsc::channel();
    let repaint: &dyn Fn() = &|| {};
    let ctx = Ctx { tx: &tx, repaint: &repaint, cancel };
    let dir = new_run_dir(tag).map_err(|e| format!("Cannot create a working folder: {e}"))?;
    let result = work(&ctx, &dir);
    let _ = fs::remove_dir_all(&dir);
    result.map_err(|stop| {
        let details = || rx.try_iter().filter_map(|e| match e {
            BuildEvent::Log(line) if line.starts_with("  ") => Some(line.trim().to_string()),
            _ => None,
        });
        match stop {
            Stop::Refused(why) => why,
            Stop::Cancelled => "Cancelled.".into(),
            Stop::BuildFailed(_, why) => std::iter::once(why).chain(details()).collect::<Vec<_>>().join("\n"),
        }
    })
}

/// The signals of a project, without building it. Uses the project, device and top of `req`.
pub fn list_signals(
    tc: &NativeToolchain, devices: &[DeviceRow], req: &BuildRequest, cancel: &AtomicBool,
) -> Result<Design, String> {
    in_scratch("signals", cancel, |ctx, dir| elaborate_project(tc, devices, req, ctx, dir, false).map(|e| e.design))
}

/// The ports of one module in a file of the project folder, without reading the modules it uses.
pub fn module_ports(
    tc: &NativeToolchain, project: &Path, file: &str, module: &str, cancel: &AtomicBool,
) -> Result<Vec<UserPort>, String> {
    in_scratch("ports", cancel, |ctx, dir| {
        let refused = |why: String| Stop::Refused(why);
        let synth_exe = tc.synth.as_ref().ok_or_else(|| refused("Yosys (fpgaflow-synth) is not installed in the toolchain".into()))?;
        let src_dir = dir.join("src");
        fs::create_dir_all(&src_dir).map_err(|e| refused(format!("Cannot create {}: {e}", src_dir.display())))?;
        let given = project_file(project, file).map_err(|why| refused(format!("{file:?}: {why}")))?;
        let source = src_dir.join(given.file_name().unwrap_or_default());
        fs::copy(&given, &source).map_err(|e| refused(format!("Cannot read {file}: {e}")))?;
        for entry in fs::read_dir(project).into_iter().flatten().flatten() {
            let name = entry.file_name().to_string_lossy().to_lowercase();
            if [".vh", ".svh", ".inc"].iter().any(|ext| name.ends_with(ext)) {
                let _ = fs::copy(entry.path(), src_dir.join(entry.file_name()));
            }
        }
        copy_data_files(project, &[dir]);
        let script = format!("{}; proc; write_json ports.json", read_verilog_command(dir, &[source]));
        if !run_script(tc, synth_exe, ctx, dir, &script)? {
            return Err(Stop::BuildFailed(Box::default(), format!("Yosys could not read {file}.")));
        }
        let json = read_netlist(&dir.join("ports.json")).map_err(refused)?;
        let empty = serde_json::Map::new();
        let modules = json["modules"].as_object().unwrap_or(&empty);
        let Some(found) = modules.get(module) else {
            let names = modules.keys().map(String::as_str).collect::<Vec<_>>().join(", ");
            return Err(refused(format!("{file} has no module {module}. It has: {names}.")));
        };
        Ok(found["ports"].as_object().unwrap_or(&empty).iter().map(|(name, p)| {
            let (msb, lsb) = crate::scope::signals::range(p, p["bits"].as_array().map_or(0, Vec::len));
            UserPort { name: name.clone(), direction: p["direction"].as_str().unwrap_or("").into(), msb, lsb }
        }).collect())
    })
}

/// A project read by Yosys, with the commands to read it again in the same folder.
struct Elaborated {
    design: Design,
    json: Value,
    synth_exe: PathBuf,
    read_cmd: String,
    top_opt: String,
    flow: String,
}

fn elaborate_project<R: Fn()>(
    tc: &NativeToolchain, devices: &[DeviceRow], req: &BuildRequest, ctx: &Ctx<'_, R>, dir: &Path, simulated: bool,
) -> Result<Elaborated, Stop> {
    let project = req.design_dir.as_ref().ok_or_else(|| Stop::Refused("Choose a project directory.".into()))?;
    let cfg = crate::core::parse_cfg(&project.join("design.cfg"));
    let pick = |given: &str, key: &str| match given.trim() {
        "" => cfg.get(key).cloned().unwrap_or_default(),
        given => given.to_string(),
    };
    let (dev, _) = resolve_device(devices, &pick(&req.device, "DEVICE")).map_err(Stop::Refused)?;
    check_family(&dev.flow).map_err(Stop::Refused)?;
    let mut top = pick(&req.top, "TOP");
    if !top.is_empty() && !valid_identifier(&top) {
        return Err(Stop::Refused(format!("The top module name {top} is not valid.")));
    }
    let synth_exe = tc.synth.as_ref().ok_or_else(|| Stop::Refused("Yosys (fpgaflow-synth) is not installed in the toolchain".into()))?;
    let src_dir = dir.join("src");
    fs::create_dir_all(&src_dir).map_err(|e| Stop::Refused(format!("Cannot create {}: {e}", src_dir.display())))?;
    let mut staging = reuse::Staging::default();
    let sources = gather_sources(req, &cfg, &src_dir, &mut staging)?;
    staging.finish(|| ());
    copy_data_files(project, &[dir, &src_dir]);
    system_build::place_if_missing(project, &[dir, &src_dir])?;
    let mut verilog = sources.hdl_v;
    let failed = |why: &str| Stop::BuildFailed(Box::default(), why.into());
    let vhdl = !sources.hdl_vhd.is_empty();
    if vhdl {
        let file = convert_vhdl(tc, ctx, &sources.hdl_vhd, &src_dir, &mut top)?;
        verilog.push(file.ok_or_else(|| failed("GHDL could not read the design."))?);
    }
    if verilog.is_empty() {
        return Err(Stop::Refused("no Verilog, SystemVerilog or VHDL sources found".into()));
    }
    let mut top_opt = if top.is_empty() { "hierarchy -auto-top".into() } else { format!("hierarchy -top {top}") };
    if simulated && !top.is_empty() && crate::system::System::exists(project) {
        // Both sides of the shared line need the same speed.
        top_opt += &format!(" -chparam CLKS_PER_BIT {SIMULATED_BIT}");
    }
    let read_cmd = read_verilog_command(dir, &verilog);
    let script = elaborate_script(&read_cmd, &top_opt, &dev.flow, SIGNALS_FILE).map_err(Stop::Refused)?;
    if !run_script(tc, synth_exe, ctx, dir, &script)? {
        return Err(failed("Yosys could not read the design."));
    }
    let json = read_netlist(&dir.join(SIGNALS_FILE)).map_err(Stop::Refused)?;
    let mut design = parse_design(&json, vhdl).map_err(Stop::Refused)?;
    for signal in &mut design.signals {
        // Name the user's file, not the copy. Lines of converted VHDL would mislead.
        signal.src = match signal.src.split('|').next() {
            Some(place) if !vhdl => place.trim_start_matches("src/").into(),
            _ => String::new(),
        };
    }
    Ok(Elaborated { design, json, synth_exe: synth_exe.clone(), read_cmd, top_opt, flow: dev.flow.clone() })
}

/// A design with the live analyzer attached, for the virtual board.
pub struct Simulation {
    pub source: String,
    pub top: String,
    /// The user's ports. The analyzer adds `ff_scope_tx` and `ff_scope_rx`.
    pub ports: Vec<UserPort>,
    /// Frequency of the capture clock if it is not an input of the design.
    pub clock_hz: Option<u64>,
    pub warnings: Vec<String>,
    /// The analyzer uses the serial line of a system, and adds no ports.
    pub shared: bool,
}

/// Clocks per bit of the analyzer on the virtual board. The real divider would be far too slow.
pub const SIMULATED_BIT: u32 = 8;

/// Attaches the analyzer for simulation and saves the probe map in the project. The virtual
/// board has no pins, so a UART conflict does not matter here.
pub fn simulation_source(
    tc: &NativeToolchain, devices: &[DeviceRow], req: &BuildRequest, cancel: &AtomicBool,
) -> Result<Simulation, String> {
    let s = req.scope.as_ref().ok_or("Choose the probes first.")?;
    s.validate()?;
    in_scratch("simulation", cancel, |ctx, dir| {
        let Elaborated { design, json, synth_exe, read_cmd, top_opt, flow } = elaborate_project(tc, devices, req, ctx, dir, true)?;
        let failed = |why: String| Stop::BuildFailed(Box::default(), why);
        let cells = json["modules"][&design.top]["cells"].as_object();
        if let Some(kind) = cells.into_iter().flatten().filter_map(|(_, c)| c["type"].as_str()).find(|t| !t.starts_with('$')) {
            return Err(Stop::Refused(format!(
                "The design uses {kind}. The virtual board has no model for it. Use a debug build on the real board."
            )));
        }
        let warnings = check_probes(&design, s).map_err(Stop::Refused)?;
        let serial = if can_join(&design, s) { Serial::Joined } else { Serial::Own(Taken::default()) };
        // Unknown bits would damage the serial data. The memory of a real device has no unknown values.
        let known = (0..s.width()).rev().map(|i| format!("ff_scope_probe[{i}]===1'b1")).collect::<Vec<_>>().join(",");
        let text = wrapper(&design, s, &serial, SIMULATED_BIT).map_err(Stop::Refused)?
            .replace(".probes(ff_scope_probe)", &format!(".probes({{{known}}})"));
        let write = |name: &str, text: &str| {
            fs::write(dir.join(name), text).map_err(|e| failed(format!("Cannot write {name}: {e}")))
        };
        write(WRAPPER_FILE, &text)?;
        write(CORE_FILE, CORE_SOURCE)?;
        let target = Target::Verilog(SIMULATION_FILE);
        let script = insert_script(&read_cmd, &top_opt, &flow, &design, s, &serial, target).map_err(Stop::Refused)?;
        if !run_script(tc, &synth_exe, ctx, dir, &script)? {
            return Err(failed("Could not attach the live analyzer.".into()));
        }
        let design_text = fs::read_to_string(dir.join(SIMULATION_FILE)).map_err(|e| failed(format!("Cannot read the debug design: {e}")))?;
        let user = power_up_at_zero(&design_text).ok_or_else(|| failed("Yosys wrote no debug design.".into()))?;
        let shared = serial == Serial::Joined;
        // The core as written simulates much faster than its netlist.
        let source = format!("{user}{text}{CORE_SOURCE}");
        if let Some(project) = &req.design_dir {
            s.map(&design.top).save(project).map_err(Stop::Refused)?;
        }
        let net = |name: &str| design.find(name).ok().and_then(|signal| signal.nets[0]);
        let clock = net(&s.clock);
        let from_input = design.ports.iter().any(|p| p.direction == "input" && net(&p.name) == clock);
        Ok(Simulation {
            source,
            top: design.top,
            ports: design.ports,
            clock_hz: (!from_input).then_some(s.clock_hz),
            warnings,
            shared,
        })
    })
}


/// The user's module from a Yosys netlist. Registers of iCE40 and ECP5 power up at zero
/// unless the design says otherwise. The contents of memories stay unknown.
fn power_up_at_zero(netlist: &str) -> Option<String> {
    // Yosys writes the line ends of the system.
    let netlist = netlist.replace("\r\n", "\n");
    let start = netlist.find("\nmodule ff_scope_user(")? + 1;
    let module = &netlist[start..start + netlist[start..].find("\nendmodule\n")? + "\nendmodule\n".len()];
    let mut out = String::new();
    for line in module.lines() {
        // A memory ends with its address range. An escaped name ends with a space.
        let register = line.starts_with("  reg ") && line.ends_with(';') && !line.ends_with("];") && !line.contains(" = ");
        match line.strip_suffix(';') {
            Some(head) if register => out += &format!("{head} = 0;\n"),
            _ => out += &format!("{line}\n"),
        }
    }
    Some(out)
}

pub(super) struct Attached {
    pub top: String,
    pub serial: Serial,
    pub pins: UartPins,
    pub depth: u32,
    pub build: ScopeBuild,
    system: Option<SystemRams>,
}

/// What can be refused before any tool runs.
pub(super) fn check_request(req: &BuildRequest, flow: &str) -> Result<(), Stop> {
    let Some(s) = &req.scope else { return Ok(()) };
    let check = || {
        check_family(flow)?;
        s.validate()?;
        s.clks_per_bit()?;
        s.pins()?;
        match req.design_dir {
            Some(_) if req.custom_files.is_empty() => Ok(()),
            _ => Err("The live analyzer needs a project directory.".to_string()),
        }
    };
    check().map_err(Stop::Refused)
}

pub(super) struct Source<'a> {
    pub read_cmd: &'a str,
    pub top_opt: &'a str,
    pub flow: &'a str,
    pub vhdl: bool,
    pub port_pins: &'a BTreeMap<String, String>,
}

/// Checks the analyzer settings against the elaborated design, saves the probe map in the
/// project, and writes the combined design for the normal synthesis scripts.
pub(super) fn attach<R: Fn()>(
    tc: &NativeToolchain,
    synth_exe: &Path,
    ctx: &Ctx<'_, R>,
    req: &BuildRequest,
    s: &Settings,
    out_dir: &Path,
    source: Source,
    rep: &mut BuildReport,
) -> Result<Attached, Stop> {
    let refuse = |e: std::io::Error| Stop::Refused(format!("Cannot write the debug design: {e}"));
    let mut run = |script: String| -> Result<(), Stop> {
        if run_script(tc, synth_exe, ctx, out_dir, &script)? {
            return Ok(());
        }
        ctx.log(format!("Could not attach the live analyzer. Log: {}", out_dir.join(LOG_FILE).display()));
        rep.notes = vec!["Could not attach the live analyzer".into()];
        Err(Stop::BuildFailed(Box::new(rep.clone()), "could not attach the live analyzer".into()))
    };
    ctx.log("Attaching the live analyzer…");
    let Source { read_cmd, top_opt, flow, vhdl, port_pins } = source;
    run(elaborate_script(read_cmd, top_opt, flow, SIGNALS_FILE).map_err(Stop::Refused)?)?;
    let json = read_netlist(&out_dir.join(SIGNALS_FILE)).map_err(Stop::Refused)?;
    let design = parse_design(&json, vhdl).map_err(Stop::Refused)?;
    let mut warnings = check_probes(&design, s).map_err(Stop::Refused)?;
    let serial = serial(&design, port_pins, s).map_err(Stop::Refused)?;
    if req.freq > 0.0 && s.clock_hz as f64 > req.freq * 1.001e6 {
        warnings.push(format!(
            "Timing is checked for {:.2} MHz, but the capture clock runs at {:.2} MHz.",
            req.freq,
            s.clock_hz as f64 / 1e6
        ));
    }
    let divider = s.clks_per_bit().map_err(Stop::Refused)?;
    let text = wrapper(&design, s, &serial, divider).map_err(Stop::Refused)?;
    fs::write(out_dir.join(WRAPPER_FILE), text).map_err(refuse)?;
    fs::write(out_dir.join(CORE_FILE), CORE_SOURCE).map_err(refuse)?;

    let project = req.design_dir.as_ref().ok_or_else(|| Stop::Refused("The live analyzer needs a project directory.".into()))?;
    let map = s.map(&design.top);
    let saved = map.save(project).map_err(Stop::Refused)?;
    run(insert_script(read_cmd, top_opt, flow, &design, s, &serial, Target::Rtlil(DESIGN_FILE)).map_err(Stop::Refused)?)?;

    let build = ScopeBuild {
        hash: hex(&map.hash()),
        map: saved,
        taken: match &serial {
            Serial::Own(taken) => taken.inputs.iter().chain(&taken.outputs).cloned().collect(),
            Serial::Joined => Vec::new(),
        },
        warnings,
    };
    ctx.log(format!("  {} probe bits on {}, {} samples, map {}", map.width(), s.clock, s.depth, build.hash));
    if !build.taken.is_empty() {
        ctx.log(format!("  The analyzer uses the pins of {}. The design does not reach them in this image.", build.taken.join(", ")));
    }
    if serial == Serial::Joined {
        ctx.log("  The analyzer shares the system's serial line. The console and the loader still work.");
    }
    for warning in &build.warnings {
        ctx.log(format!("  Warning: {warning}"));
    }
    Ok(Attached { top: design.top, serial, pins: s.pins().map_err(Stop::Refused)?, depth: s.depth, build, system: SystemRams::new(project) })
}

impl Attached {
    pub fn read_cmd(&self) -> String {
        format!("read_rtlil {DESIGN_FILE}")
    }

    /// The user's ports that this image does not have.
    pub fn taken(&self) -> Option<&Taken> {
        match &self.serial {
            Serial::Own(taken) => Some(taken),
            Serial::Joined => None,
        }
    }

    pub fn constrain(&self, merged: &mut ParsedConstraints, native: &mut String, format: &str) {
        if self.serial == Serial::Joined {
            return;
        }
        for port in &self.build.taken {
            let bit = format!("{port}[0]");
            for name in [port, &bit] {
                merged.pins.remove(name);
                merged.io_types.remove(name);
                merged.clocks.remove(name);
            }
        }
        for (port, pin) in [("ff_scope_tx", &self.pins.tx), ("ff_scope_rx", &self.pins.rx)] {
            merged.pins.insert(port.into(), pin.clone());
            merged.io_types.insert(port.into(), self.pins.io.clone());
        }
        // Without native constraints the file is written from the merged set.
        if !native.trim().is_empty() {
            *native = swap_pins(format, native, &self.build.taken, &self.pins);
        }
    }

    /// The comparison with the original RTL covers the user's ports only.
    pub fn hide_ports(&self, ports: &mut CheckPorts) {
        ports.inputs.retain(|(n, _)| n != "ff_scope_rx");
        ports.outputs.retain(|(n, _)| n != "ff_scope_tx");
    }

    pub fn check_memory(&self, tc: &NativeToolchain, dev: &DeviceRow, module: &Value) -> Result<(), Stop> {
        let (Some(limit), Some(cells)) = (block_rams(tc, dev), module["cells"].as_object()) else { return Ok(()) };
        let (mut user, mut scope, mut system) = (0, 0, self.system.clone());
        for (name, cell) in cells {
            let kind = cell["type"].as_str().unwrap_or("");
            if kind.starts_with("SB_RAM40_4K") || matches!(kind, "DP16KD" | "PDPW16KD") {
                *if name.starts_with("ff_scope_core.") { &mut scope } else { &mut user } += 1;
                if let Some(system) = &mut system {
                    system.count(name);
                }
            }
        }
        memory_verdict(&dev.device, user, scope, limit, self.depth, system.as_ref()).map_err(Stop::Refused)
    }
}

fn block_rams(tc: &NativeToolchain, dev: &DeviceRow) -> Option<usize> {
    if dev.flow == "ice40" {
        let text = fs::read_to_string(tc.icebox_dir().join(format!("chipdb-{}.txt", dev.die_name()))).ok()?;
        return Some(text.lines().filter(|l| l.starts_with(".ramb_tile ")).count());
    }
    let name = dev.nextpnr_name();
    [("12k", 56), ("25k", 56), ("45k", 108), ("85k", 208)].into_iter()
        .find(|(size, _)| name.ends_with(size))
        .map(|(_, blocks)| blocks)
}

/// `user` counts everything outside the analyzer, a system's own parts included.
fn memory_verdict(
    device: &str, user: usize, scope: usize, limit: usize, depth: u32, system: Option<&SystemRams>,
) -> Result<(), String> {
    if user + scope <= limit {
        return Ok(());
    }
    // Capture memory scales with the depth, and program memory with its size.
    let fits = |user: usize, deepest: u32| DEPTHS.into_iter().rev()
        .find(|&d| d <= deepest && user + (scope * d as usize).div_ceil(depth as usize) <= limit);
    let same_memory = fits(user, depth - 1);
    let mut advice = same_memory.map(|d| format!("a depth of {d} samples")).into_iter().collect::<Vec<_>>();
    if let Some(s) = system {
        let smaller = s.sizes.iter().rev().filter(|kb| **kb < s.memory_kb).find_map(|kb| {
            let program = (s.program * *kb as usize).div_ceil(s.memory_kb as usize);
            Some((kb, fits(user - s.program + program, depth)?))
        });
        if let Some((kb, d)) = smaller.filter(|(_, d)| Some(*d) > same_memory) {
            advice.push(format!("{kb} KB of program memory with {d} samples"));
        }
    }
    let advice = if advice.is_empty() {
        "Probe fewer bits, or choose a larger device.".into()
    } else {
        format!("Use {}.", advice.join(", or "))
    };
    let parts = match system {
        None => format!("{scope} of them for the analyzer"),
        Some(s) => {
            let blocks = user - s.program - s.registers - s.keys;
            let blocks = if blocks > 0 { format!(", {blocks} for your blocks") } else { String::new() };
            format!("{} for {} KB of program memory, {} for the CPU registers, {} for typed text{blocks} and {scope} for the analyzer",
                s.program, s.memory_kb, s.registers, s.keys)
        }
    };
    Err(format!("The debug image needs {} block RAMs, {parts}. {device} has {limit}. {advice}", user + scope))
}

/// Removes the statements of taken ports and adds the analyzer's pins. Other text stays as written.
fn swap_pins(format: &str, text: &str, taken: &[String], pins: &UartPins) -> String {
    let names = |statement: &str| {
        let mut words = statement.split(|c: char| c.is_whitespace() || "\";".contains(c));
        words.any(|w| taken.iter().any(|t| w == t || w.strip_suffix("[0]") == Some(t)))
    };
    let mut out = String::new();
    for line in text.lines() {
        let code = line.split('#').next().unwrap_or("");
        if !names(code) {
            let _ = writeln!(out, "{line}");
            continue;
        }
        for statement in code.split(';').filter(|s| !s.trim().is_empty() && !names(s)) {
            let _ = writeln!(out, "{};", statement.trim());
        }
    }
    for (port, pin) in [("ff_scope_tx", &pins.tx), ("ff_scope_rx", &pins.rx)] {
        let _ = match format {
            "pcf" => writeln!(out, "set_io {port} {pin}"),
            _ => writeln!(out, "LOCATE COMP \"{port}\" SITE \"{pin}\";\nIOBUF PORT \"{port}\" IO_TYPE={};", pins.io),
        };
    }
    out
}

#[cfg(test)]
pub(super) mod tests {
    use super::*;
    use crate::core::{read_devices, EXIT_OK, EXIT_REFUSED};
    use crate::scope::settings::{Probe, ScopeMap, MAP_DIR};
    use crate::workspace::{generate_project_files, processor_project, BoardPreset, ProjectLang, ProjectTemplate, BOARD_PRESETS};

    #[test]
    fn scope_check_bench() {
        let taken = Taken { inputs: vec!["uart_rx".into()], outputs: vec!["uart_tx".into()] };
        let tb = check_tb_with_reset("demo", Some("routed"), &[("clk".into(), 1)], &[("led".into(), 4)],
            "clk", 32, 2, None, None, Some(&taken));
        let (rtl, gate) = tb.split_once("demo u_rtl (").unwrap().1.split_once("routed u_gate (").unwrap();
        let gate = gate.split_once(");\n").unwrap().0;
        assert!(rtl.contains(".uart_rx(1'b1)") && rtl.contains(".uart_tx()") && !rtl.contains("ff_scope"), "{rtl}");
        assert!(gate.contains(".ff_scope_rx(1'b1)") && gate.contains(".ff_scope_tx()") && !gate.contains("uart_"), "{gate}");
        assert!(!tb.contains("reg [0:0] ff_scope_rx"));
    }

    #[test]
    fn scope_constraints_replace_taken_ports() {
        let taken = ["uart_tx".to_string()];
        let pins = UartPins { tx: "B12".into(), rx: "B10".into(), io: "LVCMOS33".into() };
        let pcf = "# uart pins\nset_io clk J3\nset_io -nowarn uart_tx B12\nset_io uart_tx2 A1\nset_frequency clk 12\n";
        assert_eq!(swap_pins("pcf", pcf, &taken, &pins),
            "# uart pins\nset_io clk J3\nset_io uart_tx2 A1\nset_frequency clk 12\nset_io ff_scope_tx B12\nset_io ff_scope_rx B10\n");
        let lpf = "LOCATE COMP \"uart_tx\" SITE \"L4\"; IOBUF PORT \"uart_tx\" IO_TYPE=LVCMOS33;\n\
                   LOCATE COMP \"clk\" SITE \"G2\"; LOCATE COMP \"uart_tx\" SITE \"L4\";";
        let out = swap_pins("lpf", lpf, &taken, &pins);
        assert!(!out.contains("\"uart_tx\"") && out.contains("LOCATE COMP \"clk\" SITE \"G2\";"), "{out}");
        assert!(out.contains("\nLOCATE COMP \"ff_scope_rx\" SITE \"B10\";\nIOBUF PORT \"ff_scope_rx\" IO_TYPE=LVCMOS33;\n"), "{out}");
    }

    #[test]
    fn registers_power_up_at_zero() {
        let text = "/* Yosys */\n\nmodule ff_live_scope(clk);\n  reg other;\nendmodule\n\nmodule ff_scope_user(clk);\n  reg [4:0] count;\n  \
                    reg \\u.x[3] ;\n  reg set = 1'h1;\n  reg [7:0] memory [255:0];\n  wire w;\nendmodule\n\nmodule z;\nendmodule\n";
        assert_eq!(power_up_at_zero(&text.replace('\n', "\r\n")), power_up_at_zero(text));
        assert_eq!(power_up_at_zero(text).unwrap(),
            "module ff_scope_user(clk);\n  reg [4:0] count = 0;\n  reg \\u.x[3]  = 0;\n  reg set = 1'h1;\n  reg [7:0] memory [255:0];\n  wire w;\nendmodule\n");
        assert_eq!(power_up_at_zero("module other;\nendmodule\n"), None);
    }

    #[test]
    fn scope_memory_budget() {
        assert_eq!(memory_verdict("X", 8, 8, 16, 1024, None), Ok(()));
        assert_eq!(memory_verdict("X", 0, 8, 16, 1024, None), Ok(()));
        let err = memory_verdict("iCE40HX1K", 0, 32, 16, 4096, None).unwrap_err();
        assert!(err.contains("32") && err.contains("16") && err.contains("depth of 1024"), "{err}");
        let err = memory_verdict("iCE40HX1K", 14, 32, 16, 4096, None).unwrap_err();
        assert!(err.contains("depth of 256"), "{err}");
        let err = memory_verdict("iCE40HX1K", 16, 1, 16, 256, None).unwrap_err();
        assert!(err.contains("fewer") && !err.contains("depth of"), "{err}");
    }

    #[test]
    fn memory_budget() {
        // 12 KB on the HX8K, with 32 probes at 4096 samples.
        let mut system = SystemRams { memory_kb: 12, sizes: &[4, 8, 12], program: 0, registers: 0, keys: 0 };
        let names = (0..24).map(|i| format!("ff_scope_dut.ff_core.memory.0.{i}")).chain((0..4).map(|i| format!("ff_core.cpu.cpuregs.0.{i}")))
            .chain(["ff_core.keys.0.0".into(), "ff_scope_dut.fade.table.0".into()]).collect::<Vec<_>>();
        names.iter().for_each(|n| system.count(n));
        assert_eq!((system.program, system.registers, system.keys), (24, 4, 1));
        let err = memory_verdict("iCE40HX8K", 30, 32, 32, 4096, Some(&system)).unwrap_err();
        for part in ["62 block RAMs", "24 for 12 KB of program memory", "4 for the CPU registers", "1 for typed text", "1 for your blocks",
            "32 for the analyzer", "has 32", "a depth of 256 samples, or 8 KB of program memory with 1024 samples"] {
            assert!(err.contains(part), "{part}: {err}");
        }
        // Where a smaller depth is enough, the memory stays.
        let err = memory_verdict("iCE40HX8K", 30, 8, 32, 1024, Some(&system)).unwrap_err();
        assert!(err.contains("256 samples, or 8 KB of program memory with 1024 samples"), "{err}");
        assert_eq!(memory_verdict("iCE40HX8K", 30, 2, 32, 256, Some(&system)), Ok(()));
    }

    // ---- With the real tools

    pub(in crate::engine) struct Project {
        base: PathBuf,
        pub dir: PathBuf,
    }

    impl Project {
        pub fn new(tag: &str, files: Vec<(String, String)>) -> Self {
            static NEXT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            let base = std::env::temp_dir().join(format!("ff scope build {tag} {} {id}", std::process::id()));
            let _ = fs::remove_dir_all(&base);
            let dir = base.join("my project");
            fs::create_dir_all(&dir).unwrap();
            crate::workspace::write_files(&dir, &files).unwrap();
            Self { base, dir }
        }

        pub fn counter(board: &str) -> Self {
            Self::new(board, generate_project_files("demo", &preset(board).target(), ProjectTemplate::Counter, ProjectLang::Verilog))
        }

        pub fn build(&self, scope: Option<Settings>) -> (i32, Option<BuildReport>, String) {
            self.build_with(scope, |_| {})
        }

        pub fn build_with(&self, scope: Option<Settings>, change: impl Fn(&mut BuildRequest)) -> (i32, Option<BuildReport>, String) {
            let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
            let tc = NativeToolchain::detect(root).unwrap();
            let cfg = crate::core::parse_cfg(&self.dir.join("design.cfg"));
            let mut req = BuildRequest {
                // A debug build must ignore stored results without being told to.
                force_rebuild: scope.is_none(),
                root: root.into(),
                wsl_distro: None,
                design_dir: Some(self.dir.clone()),
                custom_files: vec![],
                device: String::new(),
                package: String::new(),
                top: String::new(),
                freq: cfg["FREQ"].parse().unwrap(),
                objective: Default::default(),
                effort: "fast".into(),
                seeds: 1,
                route_top: None,
                sim: "auto".into(),
                auto_pins: false,
                allow_unconstrained: false,
                no_check: false,
                no_formal: false,
                scope,
                ..Default::default()
            };
            change(&mut req);
            let (tx, rx) = std::sync::mpsc::channel();
            run_native_build(&tc, &read_devices(root), req, tx, || {}, Arc::default(), Arc::default());
            let mut log = String::new();
            let mut done = None;
            for event in rx {
                match event {
                    BuildEvent::Log(line) => log += &(line + "\n"),
                    BuildEvent::Done(code, report) => done = Some((code, report)),
                    _ => {}
                }
            }
            let (code, report) = done.unwrap();
            (code, report, log)
        }
    }

    impl Drop for Project {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.base);
        }
    }

    pub(in crate::engine) fn preset(id: &str) -> &'static BoardPreset {
        BOARD_PRESETS.iter().find(|b| b.id == id).unwrap()
    }

    pub(in crate::engine) fn settings(board: &str, depth: u32, probes: &[(&str, i64, i64)]) -> Settings {
        Settings {
            version: 1,
            board: Some(board.into()),
            pins: None,
            clock: "clk".into(),
            clock_hz: (preset(board).clk_mhz * 1e6) as u64,
            depth,
            pre: 0,
            take_uart: false,
            probes: probes.iter().map(|&(name, msb, lsb)| Probe {
                name: name.into(), msb, lsb, trigger: "x".repeat((msb - lsb) as usize + 1),
            }).collect(),
        }
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn normal_build_is_unchanged() {
        let p = Project::counter("icestick");
        let (code, before, log) = p.build(None);
        assert_eq!(code, EXIT_OK, "{log}");
        let s = settings("icestick", 256, &[("count", 7, 0)]);
        s.save(&p.dir).unwrap();
        let (code, debug, log) = p.build(Some(s));
        assert_eq!(code, EXIT_OK, "{log}");
        let (code, after, log) = p.build(None);
        assert_eq!(code, EXIT_OK, "{log}");
        let (before, debug, after) = (before.unwrap(), debug.unwrap(), after.unwrap());
        assert_eq!(after.sha256, before.sha256);
        assert_ne!(debug.sha256, before.sha256);
        assert!(after.scope.is_none());
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn debug_build_passes() {
        for board in ["icestick", "ice40hx8k", "ulx3s"] {
            let p = Project::counter(board);
            let s = settings(board, 1024, &[("count", 7, 0), ("rst", 0, 0)]);
            let (code, report, log) = p.build(Some(s.clone()));
            assert_eq!(code, EXIT_OK, "{board}: {log}");
            let report = report.unwrap();
            assert_eq!((report.check_state.as_str(), report.formal_state.as_str()), ("pass", "pass"), "{log}");
            assert!(!report.reused);
            let scope = report.scope.unwrap();
            assert!(scope.taken.is_empty() && scope.warnings.is_empty(), "{scope:?}");
            assert_eq!(scope.map.parent().unwrap(), p.dir.join(MAP_DIR));
            let map = s.map("demo");
            assert_eq!(scope.hash, hex(&map.hash()));
            assert_eq!(ScopeMap::find(&p.dir, &map.hash()).unwrap(), Some(map));
        }
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn every_memory_shape_is_checked() {
        // Together these use each width of ECP5 block RAM, with and without unused bits.
        for (board, depth, msb) in [
            ("ice40hx8k", 256, 24), ("ulx3s", 256, 24), ("ulx3s", 256, 9), ("ulx3s", 1024, 0), ("ulx3s", 1024, 1),
            ("ulx3s", 1024, 20), ("ulx3s", 4096, 4), ("ulx3s", 4096, 8), ("ulx3s", 4096, 24),
        ] {
            let p = Project::counter(board);
            let (code, report, log) = p.build(Some(settings(board, depth, &[("count", msb, 0)])));
            assert_eq!(code, EXIT_OK, "{board} {depth} x {}: {log}", msb + 1);
            let report = report.unwrap();
            assert_eq!((report.check_state.as_str(), report.formal_state.as_str()), ("pass", "pass"), "{log}");
        }
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn pll_capture_clock_routes() {
        let mut files = generate_project_files("demo", &preset("ice40hx8k").target(), ProjectTemplate::Counter, ProjectLang::Verilog);
        files.retain(|(name, _)| !name.starts_with("tb_"));
        files.iter_mut().find(|(name, _)| name == "demo.v").unwrap().1 = "module demo(input wire clk, output wire [7:0] led);
            wire fast;
            SB_PLL40_CORE #(.FEEDBACK_PATH(\"SIMPLE\"),.DIVR(4'd0),.DIVF(7'd63),.DIVQ(3'd5),.FILTER_RANGE(3'd1))
                pll(.REFERENCECLK(clk),.PLLOUTGLOBAL(fast),.RESETB(1'b1),.BYPASS(1'b0));
            reg [7:0] count = 0;
            always @(posedge fast) count <= count + 1'b1;
            assign led = count;
        endmodule\n".into();
        let p = Project::new("pll", files);
        let mut s = settings("ice40hx8k", 256, &[("count", 7, 0)]);
        (s.clock, s.clock_hz) = ("fast".into(), 24_000_000);
        // Studio has no model of the PLL, so the checks give no verdict, as for a normal build.
        let (code, report, log) = p.build(Some(s));
        assert_eq!(code, crate::core::EXIT_NOT_RUN, "{log}");
        let report = report.unwrap();
        assert!(report.build_ok && report.scope.is_some(), "{log}");
        assert!(log.contains("met"), "{log}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn vhdl_debug_build() {
        let target = preset("icestick").target();
        let p = Project::new("vhdl", generate_project_files("demo", &target, ProjectTemplate::Counter, ProjectLang::Vhdl));
        let (code, report, log) = p.build(Some(settings("icestick", 256, &[("count", 7, 0)])));
        assert_eq!(code, EXIT_OK, "{log}");
        assert!(report.unwrap().scope.is_some());
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn uart_takeover() {
        let p = Project::new("cpu", processor_project(preset("ice40hx8k"), "lab").unwrap());
        let mut s = settings("ice40hx8k", 1024, &[("core.cpu_state", 6, 0), ("core.mem_valid", 0, 0)]);
        let (code, _, log) = p.build(Some(s.clone()));
        assert_eq!(code, EXIT_REFUSED);
        assert!(log.contains("uart_tx") && log.contains("B12"), "{log}");
        s.take_uart = true;
        let (code, report, log) = p.build(Some(s));
        assert_eq!(code, EXIT_OK, "{log}");
        assert_eq!(report.unwrap().scope.unwrap().taken, ["uart_tx"]);
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn too_deep() {
        let p = Project::counter("icestick");
        let rtl = fs::read_to_string(p.dir.join("demo.v")).unwrap();
        let (head, _) = rtl.rsplit_once("endmodule").unwrap();
        fs::write(p.dir.join("demo.v"), format!("{head}    reg [31:0] wide = 1;\n    always @(posedge clk) wide <= {{wide[30:0], wide[31]}};\nendmodule\n")).unwrap();
        let (code, _, log) = p.build(Some(settings("icestick", 4096, &[("wide", 31, 0)])));
        assert_eq!(code, EXIT_REFUSED, "{log}");
        assert!(log.contains("depth of 1024"), "{log}");
        assert!(!log.contains("Place & route"), "{log}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn unwritable_map() {
        let p = Project::counter("icestick");
        fs::write(p.dir.join(MAP_DIR), "a plain file").unwrap();
        let (code, _, log) = p.build(Some(settings("icestick", 256, &[("count", 7, 0)])));
        assert_eq!(code, EXIT_REFUSED);
        assert!(log.contains("probe map") && !log.contains("Synthesis (Yosys)"), "{log}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn missing_probe_stops_before_synthesis() {
        let p = Project::counter("icestick");
        let (code, _, log) = p.build(Some(settings("icestick", 256, &[("cuont", 7, 0)])));
        assert_eq!(code, EXIT_REFUSED);
        assert!(log.contains("Did you mean count?") && !log.contains("Synthesis (Yosys)"), "{log}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn other_family() {
        let p = Project::counter("tang9");
        let mut s = settings("icestick", 256, &[("count", 7, 0)]);
        s.board = Some("tang9".into());
        let (code, _, log) = p.build(Some(s));
        assert_eq!(code, EXIT_REFUSED);
        assert!(log.contains("The live analyzer supports iCE40 and ECP5 in this version."), "{log}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn system_debug_build_passes() {
        for (board, samples) in [("ice40hx8k", 256), ("ulx3s", 1024)] {
            let p = Project::new(board, crate::system::new_project(preset(board), "demo", true).unwrap());
            let mut probes = vec![("fade.level", 7, 0), ("fade.speed", 3, 0), ("ff_core.wb_cyc", 0, 0), ("ff_core.wb_we", 0, 0)];
            probes.push(("ff_core.wb_dat_w", 15, 0));
            let mut s = settings(board, samples, &probes);
            s.clock = "clk".into();
            let (code, report, log) = p.build(Some(s));
            assert_eq!(code, EXIT_OK, "{board}: {log}");
            let report = report.unwrap();
            assert_eq!((report.check_state.as_str(), report.formal_state.as_str()), ("pass", "pass"), "{log}");
            assert!(report.scope.unwrap().taken.is_empty() && log.contains("shares the system's serial line"), "{log}");
        }
    }
}
