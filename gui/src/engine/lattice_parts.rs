// SPDX-License-Identifier: MPL-2.0
//! An order code can select a different die from the model's default.
//! Generate the package groups with scripts/lattice_parts.py.
use super::{DeviceRow, PartChoice};
use std::sync::OnceLock;

struct Group {
    model: &'static str,
    die: &'static str,
    package: &'static str,
    codes: String,
}

// Reviewed same-fabric orders. A separate IDCODE marks builds that need
// explicit packing and validation, and sometimes a pin translation.
struct Overlay {
    model: &'static str,
    die: &'static str,
    package: &'static str,
    part: &'static str,
    router: &'static str,
    idcode: Option<&'static str>,
}

fn overlays() -> &'static [Overlay] {
    static ORDERS: OnceLock<Vec<Overlay>> = OnceLock::new();
    ORDERS.get_or_init(|| {
        include_str!("../../../lib/open_lattice_auto.tsv")
            .lines()
            .skip(1)
            .chain(
                include_str!("../../../lib/open_lattice_machxo.tsv")
                    .lines()
                    .skip(1),
            )
            .chain(
                include_str!("../../../lib/open_lattice_extra.tsv")
                    .lines()
                    .skip(1),
            )
            .chain(
                include_str!("../../../lib/open_lattice_wlcsp.tsv")
                    .lines()
                    .skip(1),
            )
            .map(|line| {
                let mut cols = line.split('\t');
                Overlay {
                    model: cols.next().unwrap(),
                    die: cols.next().unwrap(),
                    package: cols.next().unwrap(),
                    part: cols.next().unwrap(),
                    router: cols.next().unwrap(),
                    idcode: cols.next(),
                }
            })
            .collect()
    })
}

pub(super) fn router_code(part: &str) -> &str {
    overlays()
        .iter()
        .find(|row| row.part == part)
        .map_or(part, |row| row.router)
}

struct Pad {
    die: &'static str,
    package: &'static str,
    pin: &'static str,
    router_pin: &'static str,
    site: &'static str,
    bank: &'static str,
    bel: &'static str,
}

fn pads(model: &str, package: &str) -> Vec<&'static Pad> {
    // Show a shared subset in the planner, but only translate the exact
    // variants that need it. ZC QFN72 and HE CABGA484 route directly.
    let mapped = match package {
        "TQFP100" | "CSFBGA132" => model.starts_with("LCMXO3LF-") || model.starts_with("LAMXO3LF-"),
        "FTBGA256" | "QFN72" => model == "LCMXO3D-4300" || model.starts_with("LCMXO3D-4300HC-"),
        "CABGA484" => model == "LAMXO3D-9400" || model.starts_with("LAMXO3D-9400ZC-"),
        _ => false,
    };
    if !mapped {
        return Vec::new();
    }
    static PADS: OnceLock<Vec<Pad>> = OnceLock::new();
    let Some(die) = machxo_die(model, package) else {
        return Vec::new();
    };
    PADS.get_or_init(|| {
        include_str!("../../../lib/open_lattice_machxo_pins.tsv")
            .lines()
            .skip(1)
            .chain(
                include_str!("../../../lib/open_lattice_extra_pins.tsv")
                    .lines()
                    .skip(1),
            )
            .map(|line| {
                let mut fields = line.split('\t');
                Pad {
                    die: fields.next().unwrap(),
                    package: fields.next().unwrap(),
                    pin: fields.next().unwrap(),
                    router_pin: fields.next().unwrap(),
                    site: fields.next().unwrap(),
                    bank: fields.next().unwrap(),
                    bel: fields.next().unwrap(),
                }
            })
            .collect()
    })
    .iter()
    .filter(|p| p.die == die && p.package == package)
    .collect()
}

pub(super) fn translated_pins(model: &str, package: &str) -> Vec<String> {
    pads(model, package)
        .iter()
        .map(|p| p.pin.to_owned())
        .collect()
}

pub(super) fn pin_table(model: &str, package: &str) -> String {
    let mut table = String::new();
    for p in pads(model, package) {
        if table.is_empty() {
            table.push_str("pin\tbank\tsite\n");
        }
        table.push_str(&format!("{}\t{}\t{}\n", p.pin, p.bank, p.site));
    }
    table
}

// Preserve pins.lpf in the requested package. Allow only one statement per
// line so no untranslated SITE can be forwarded to the donor package.
pub(super) fn router_lpf(
    choice: &PartChoice,
    source: &std::path::Path,
    ports: &[(String, usize)],
) -> Result<std::path::PathBuf, String> {
    let pins = pads(&choice.part, &choice.package);
    if pins.is_empty() {
        return Ok(source.to_path_buf());
    }
    let mut output = String::new();
    let mut assigned = std::collections::HashSet::new();
    let mut occupied = std::collections::HashSet::new();
    let data = std::fs::read_to_string(source).map_err(|e| e.to_string())?;
    for raw in data.lines() {
        let line = raw.split('#').next().unwrap().trim();
        if line.is_empty() || line.starts_with("//") {
            continue;
        }
        let Some(statement) = line.strip_suffix(';').filter(|s| !s.contains(';')) else {
            return Err(format!("Expected one LPF statement per line: {line}"));
        };
        let fields: Vec<_> = statement.split_whitespace().collect();
        match fields.as_slice() {
            [loc, comp, port, site, pin]
                if loc.eq_ignore_ascii_case("LOCATE")
                    && comp.eq_ignore_ascii_case("COMP")
                    && site.eq_ignore_ascii_case("SITE") =>
            {
                let pin = pin.trim_matches('"');
                let port = port.trim_matches('"');
                let pad = pins
                    .iter()
                    .find(|p| p.pin == pin)
                    .ok_or_else(|| format!("No checked pad for {} pin {pin}", choice.part))?;
                if !assigned.insert(port) || !occupied.insert(pin) {
                    return Err(format!("Duplicate LPF location for {port} or pin {pin}"));
                }
                output.push_str(&format!(
                    "LOCATE COMP \"{port}\" SITE \"{}\";\n",
                    pad.router_pin
                ));
            }
            [cmd, ..]
                if cmd.eq_ignore_ascii_case("FREQUENCY") || cmd.eq_ignore_ascii_case("IOBUF") =>
            {
                output.push_str(line);
                output.push('\n');
            }
            _ => {
                return Err(format!(
                    "Unsupported LPF for translated MachXO pins: {line}"
                ))
            }
        }
    }
    for (port, width) in ports {
        for i in 0..*width {
            let name = if *width == 1 {
                port.clone()
            } else {
                format!("{port}[{i}]")
            };
            if !assigned.remove(name.as_str()) {
                return Err(format!("Missing LPF location for {name}"));
            }
        }
    }
    if !assigned.is_empty() {
        return Err("LPF includes unknown port locations".into());
    }
    let dest = source.with_file_name("router.lpf");
    std::fs::write(&dest, output).map_err(|e| e.to_string())?;
    Ok(dest)
}

fn extension(part: &str) -> Option<&'static Overlay> {
    overlays()
        .iter()
        .find(|o| o.part == part && o.idcode.is_some())
}

pub(super) fn prepare_machxo_config(
    choice: &PartChoice,
    config: &std::path::Path,
    netlist: &std::path::Path,
    constraints: &super::ParsedConstraints,
    pack: &mut std::process::Command,
) -> Result<(), String> {
    let Some(order) = extension(&choice.part) else {
        return Ok(());
    };
    let text = std::fs::read_to_string(config).map_err(|e| e.to_string())?;
    for (prefix, value) in [
        (".device ", order.die),
        (".variant ", variant(order.router)),
        (".comment Part: ", order.router),
    ] {
        if !text
            .lines()
            .filter_map(|l| l.strip_prefix(prefix))
            .eq([value])
        {
            return Err(format!(
                "Unexpected MachXO route identity, expected {prefix}{value}"
            ));
        }
    }
    let pins = pads(order.part, order.package);
    if !pins.is_empty() {
        let bytes = std::fs::read(netlist).map_err(|e| e.to_string())?;
        let design: serde_json::Value =
            serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
        let cells = design["modules"]
            .as_object()
            .and_then(|m| m.values().next())
            .and_then(|top| top["cells"].as_object())
            .ok_or("Missing routed MachXO cells")?;
        let mut seen = 0;
        for (name, cell) in cells.iter().filter(|(_, c)| c["type"] == "TRELLIS_IO") {
            let port = name.strip_suffix("$tr_io").unwrap_or(name);
            let pad = pins
                .iter()
                .find(|p| constraints.pins.get(port).is_some_and(|pin| pin == p.pin))
                .ok_or_else(|| format!("No mapped location for routed port {name}"))?;
            let a = &cell["attributes"];
            if a["LOC"] != pad.router_pin || a["NEXTPNR_BEL"] != pad.bel {
                return Err(format!(
                    "Routed pad mismatch at {port}, expected {}",
                    pad.site
                ));
            }
            seen += 1;
        }
        if seen != constraints.pins.len() {
            return Err("Routed and requested MachXO I/O counts differ".into());
        }
    }
    // Keep the route's supported .variant for Trellis, which does not
    // list the LF640. Use the reviewed target ID in the Verify ID command.
    let text = text.replace(
        &format!(".comment Part: {}", order.router),
        &format!(".comment Part: {}", order.part),
    );
    std::fs::write(config, text).map_err(|e| e.to_string())?;
    pack.args(["--idcode", order.idcode.unwrap()]);
    Ok(())
}

pub(super) fn check_machxo_image(part: &str, path: &std::path::Path) -> Result<(), String> {
    let Some(order) = extension(part) else {
        return Ok(());
    };
    let data = std::fs::read(path).map_err(|e| e.to_string())?;
    // Trellis emits an LSCC preamble and longer dummy runs on MachXO3D.
    let xo3d = order.die.starts_with("LCMXO3D-");
    let mut prefix = Vec::new();
    if xo3d {
        prefix.extend_from_slice(b"LSCC");
    }
    prefix.extend_from_slice(b"\xff\0Part: ");
    prefix.extend_from_slice(part.as_bytes());
    prefix.push(0);
    prefix.extend(std::iter::repeat_n(0xff, if xo3d { 7 } else { 3 }));
    prefix.extend_from_slice(b"\xbd\xb3");
    prefix.extend(std::iter::repeat_n(0xff, if xo3d { 18 } else { 2 }));
    prefix.extend_from_slice(b"\x3b\0\0\0\xe2\0\0\0");
    let id = u32::from_str_radix(&order.idcode.unwrap()[2..], 16).unwrap();
    prefix.extend_from_slice(&id.to_be_bytes());
    if !data.starts_with(&prefix) {
        let _ = std::fs::remove_file(path);
        return Err(format!("Invalid MachXO header or Verify ID for {part}"));
    }
    Ok(())
}

fn groups() -> &'static [Group] {
    static GROUPS: OnceLock<Vec<Group>> = OnceLock::new();
    GROUPS.get_or_init(|| {
        let mut all: Vec<_> = include_str!("../../../lib/lattice_parts.tsv")
            .lines()
            .skip(1)
            .map(|line| {
                let mut cols = line.split('\t');
                Group {
                    model: cols.next().unwrap(),
                    die: cols.next().unwrap(),
                    package: cols.next().unwrap(),
                    codes: cols.next().unwrap().to_owned(),
                }
            })
            .collect();
        for &Overlay {
            model,
            die,
            package,
            part,
            ..
        } in overlays()
        {
            if let Some(g) = all
                .iter_mut()
                .find(|g| g.model == model && g.package == package)
            {
                assert_eq!(g.die, die);
                g.codes.push(',');
                g.codes.push_str(part);
            } else {
                all.push(Group {
                    model,
                    die,
                    package,
                    codes: part.to_owned(),
                });
            }
        }
        all
    })
}

pub fn supports(flow: &str) -> bool {
    matches!(flow, "machxo2" | "nexus" | "ecp5" | "ice40")
}

/// Preserve the old model/package shorthand for the only 640 in TQFP144.
fn model_for_package<'a>(model: &'a str, package: &str) -> &'a str {
    if model == "LCMXO2-640" && package == "TQFP144" {
        "LCMXO2-640U"
    } else {
        model
    }
}

/// Expand only the stock device table. Keep L and LF separate so that
/// selecting an L part in a project never silently changes it to LF.
pub(crate) fn extend(rows: &mut Vec<DeviceRow>) {
    for row in rows.iter_mut() {
        if row.family == "MachXO3" {
            row.aliases.retain(|a| !a.starts_with("LCMXO3L-"));
        }
        if row.device.starts_with("LFE5UM5G-") {
            row.speed = "8".into();
        }
    }
    for g in groups() {
        if let Some(row) = rows.iter_mut().find(|r| r.device == g.model) {
            if !row.packages.iter().any(|p| p == g.package) {
                row.packages.push(g.package.into());
            }
        } else if let Some(base) = rows
            .iter()
            .find(|r| (r.flow == "machxo2" || r.flow == "ecp5") && r.die == g.die)
        {
            let mut row = base.clone();
            row.device = g.model.into();
            row.aliases.clear();
            row.packages = vec![g.package.into()];
            // One counter per added model/package, recorded by check_lattice_parts.py.
            // The regression below enforces this before accepting a larger index.
            row.tried = "all".into();
            row.status = "checked".into();
            row.evidence = "results/lattice-parts/README.md".into();
            if overlays().iter().any(|a| a.model == g.model) {
                row.evidence = "results/open-lattice/README.md".into();
            }
            if g.model.starts_with("LA") {
                row.limits = format!(
                    "Automotive grade. Industrial timing proxy only. {}",
                    base.limits
                );
            }
            row.limits = format!(
                "Experimental. Resource totals follow the selected physical die. No hardware validation. {}",
                row.limits
            );
            rows.push(row);
        }
    }
}

/// The patched iCE40 router includes package tables absent from IceStorm's
/// text chip databases. Use the same coordinates in the planner and auto-pins.
pub fn extra_ice40_pins(die: &str, key: &str) -> Vec<(&'static str, u32, u32, u32)> {
    include_str!("../../../lib/ice40/extra_packages.txt")
        .lines()
        .filter_map(|line| {
            let mut fields = line.split_whitespace();
            if fields.next()? != die || fields.next()? != key {
                return None;
            }
            Some((
                fields.next()?,
                fields.next()?.parse().ok()?,
                fields.next()?.parse().ok()?,
                fields.next()?.parse().ok()?,
            ))
        })
        .collect()
}

struct Ice40Order {
    model: &'static str,
    package: &'static str,
    cells: u64,
    codes: &'static str,
}

struct Ice40Limits {
    lc: u64,
    ebr: u64,
    dsp: u64,
    spram: u64,
    pll: u64,
}

fn ice40_limits(model: &str) -> Option<Ice40Limits> {
    // Official Lattice datasheet resource limits for iCE40 models (including
    // binned parts built on a larger physical die and iCE40HX640).
    match model {
        "iCE40LP384" => Some(Ice40Limits { lc: 384,  ebr: 0,  dsp: 0, spram: 0, pll: 0 }),
        "iCE40LP640" => Some(Ice40Limits { lc: 640,  ebr: 8,  dsp: 0, spram: 0, pll: 0 }),
        "iCE40HX640" => Some(Ice40Limits { lc: 640,  ebr: 8,  dsp: 0, spram: 0, pll: 0 }),
        "iCE40LP1K"  => Some(Ice40Limits { lc: 1280, ebr: 16, dsp: 0, spram: 0, pll: 1 }),
        "iCE40HX1K"  => Some(Ice40Limits { lc: 1280, ebr: 16, dsp: 0, spram: 0, pll: 1 }),
        "iCE40LP4K"  => Some(Ice40Limits { lc: 3520, ebr: 20, dsp: 0, spram: 0, pll: 2 }),
        "iCE40HX4K"  => Some(Ice40Limits { lc: 3520, ebr: 20, dsp: 0, spram: 0, pll: 2 }),
        "iCE40LP8K"  => Some(Ice40Limits { lc: 7680, ebr: 32, dsp: 0, spram: 0, pll: 2 }),
        "iCE40HX8K"  => Some(Ice40Limits { lc: 7680, ebr: 32, dsp: 0, spram: 0, pll: 2 }),
        "iCE40UL640" => Some(Ice40Limits { lc: 640,  ebr: 14, dsp: 0, spram: 0, pll: 1 }),
        "iCE40UL1K"  => Some(Ice40Limits { lc: 1248, ebr: 14, dsp: 0, spram: 0, pll: 1 }),
        "iCE40LM1K"  => Some(Ice40Limits { lc: 1100, ebr: 16, dsp: 0, spram: 0, pll: 1 }),
        "iCE40LM2K"  => Some(Ice40Limits { lc: 2048, ebr: 20, dsp: 0, spram: 0, pll: 1 }),
        "iCE40LM4K"  => Some(Ice40Limits { lc: 3520, ebr: 20, dsp: 0, spram: 0, pll: 1 }),
        "iCE5LP1K"   => Some(Ice40Limits { lc: 1100, ebr: 16, dsp: 2, spram: 0, pll: 1 }),
        "iCE5LP2K"   => Some(Ice40Limits { lc: 2048, ebr: 20, dsp: 4, spram: 0, pll: 1 }),
        "iCE5LP4K"   => Some(Ice40Limits { lc: 3520, ebr: 20, dsp: 4, spram: 0, pll: 1 }),
        "iCE40UP3K"  => Some(Ice40Limits { lc: 2800, ebr: 20, dsp: 4, spram: 4, pll: 1 }),
        "iCE40UP5K"  => Some(Ice40Limits { lc: 5280, ebr: 30, dsp: 8, spram: 4, pll: 1 }),
        _ => ice40_orders().iter().find(|r| r.model == model).map(|r| Ice40Limits {
            lc: r.cells,
            ebr: u64::MAX,
            dsp: u64::MAX,
            spram: u64::MAX,
            pll: u64::MAX,
        }),
    }
}

fn ice40_orders() -> &'static [Ice40Order] {
    static GROUPS: OnceLock<Vec<Ice40Order>> = OnceLock::new();
    GROUPS.get_or_init(|| {
        include_str!("../../../lib/open_lattice_ice40.tsv")
            .lines()
            .skip(1)
            .map(|line| {
                let mut fields = line.split('\t');
                Ice40Order {
                    model: fields.next().unwrap(),
                    package: fields.nth(1).unwrap(),
                    cells: fields.next().unwrap().parse().unwrap(),
                    codes: fields.next().unwrap(),
                }
            })
            .collect()
    })
}

pub(super) fn resolve_ice40(
    d: &DeviceRow,
    rest: &str,
    given: &str,
    package: Option<String>,
) -> Result<PartChoice, String> {
    let mut part = d.device.clone();
    let pkg = if rest.is_empty() {
        package.ok_or_else(|| {
            format!(
                "{given} needs a package (--package), one of: {}",
                d.packages.join(", ")
            )
        })?
    } else {
        let suffix = rest.strip_prefix('-').unwrap_or(rest);
        let full = format!("{}-{suffix}", d.device).to_ascii_uppercase();
        let found = ice40_orders()
            .iter()
            .find(|r| r.model == d.device && r.codes.split(',').any(|code| code == full));
        // Keep old engineering targets usable by model and router package.
        // Never guess by dropping the last character, e.g. CM36A vs CM36.
        let key = if let Some(order) = found {
            part = full;
            order.package
        } else {
            suffix
        };
        let matched = d
            .packages
            .iter()
            .find(|p| p.eq_ignore_ascii_case(key))
            .ok_or_else(|| {
                format!(
                    "{given}: unsupported iCE40 order or package. Valid packages: {}",
                    d.packages.join(", ")
                )
            })?;
        if package.as_ref().is_some_and(|p| p != matched) {
            return Err(format!("{given}: conflicting package, expected {matched}"));
        }
        matched.clone()
    };
    Ok(PartChoice {
        part,
        package: pkg,
        speed: String::new(),
        message: None,
    })
}

/// nextpnr reports physical cells, including the larger fabric of binned models.
pub(super) fn ice40_capacity(
    model: &str,
    usage: &mut [crate::core::UtilItem],
) -> Result<(), String> {
    let Some(limits) = ice40_limits(model) else {
        return Ok(());
    };
    for item in usage.iter_mut() {
        let (count, label): (fn(&Ice40Limits) -> u64, &str) = match item.name.as_str() {
            "ICESTORM_LC" => (|l| l.lc, "logic cells"),
            "ICESTORM_RAM" => (|l| l.ebr, "block RAMs (EBR)"),
            "ICESTORM_DSP" | "MAC16" | "SB_MAC16" => (|l| l.dsp, "DSP blocks"),
            "ICESTORM_SPRAM" => (|l| l.spram, "SPRAM blocks"),
            "ICESTORM_PLL" | "SB_PLL40" => (|l| l.pll, "PLLs"),
            _ => continue,
        };
        let limit = count(&limits);
        if item.used > limit {
            // The smallest part of the same series that has enough of this resource.
            let series = |m: &str| m.trim_end_matches('K').trim_end_matches(|c: char| c.is_ascii_digit()).to_string();
            let larger = ice40_orders()
                .iter()
                .filter(|r| series(r.model) == series(model))
                .filter(|r| ice40_limits(r.model).is_some_and(|l| count(&l) >= item.used))
                .min_by_key(|r| r.cells)
                .map(|r| format!("such as {}", r.model))
                .unwrap_or_else(|| "or make the design smaller".into());
            return Err(format!(
                "The design needs {} {label}, but {model} has {limit}. Choose a larger part, {larger}.",
                item.used
            ));
        }
        item.total = item.total.min(limit);
        item.pct = (item.used * 100).checked_div(item.total).unwrap_or(0) as u32;
    }
    Ok(())
}

pub fn codes(d: &DeviceRow, package: &str) -> Vec<String> {
    if d.flow == "ice40" {
        return ice40_orders()
            .iter()
            .filter(|r| r.model == d.device && r.package == package)
            .flat_map(|r| r.codes.split(',').map(str::to_owned))
            .collect();
    }
    let model = model_for_package(&d.device, package);
    groups()
        .iter()
        .find(|g| g.model == model && g.package == package)
        .map(|g| g.codes.split(',').map(str::to_owned).collect())
        .unwrap_or_default()
}

/// The same Trellis die supplies the trial pins, pin planner and routed grid.
/// In addition to MachXO, automotive ECP5 names need their physical LFE5 die.
pub(crate) fn machxo_die(device: &str, package: &str) -> Option<&'static str> {
    let name = device.trim().to_ascii_uppercase();
    if !name.starts_with("LCMXO") && !name.starts_with("LAMXO") && !name.starts_with("LAE5") {
        return None;
    }
    let package = package.trim().to_ascii_uppercase();
    let model = model_for_package(&name, &package);
    groups()
        .iter()
        .find(|g| {
            (package.is_empty() || package == g.package)
                && (model == g.model
                    || (name.starts_with(g.model) && g.codes.split(',').any(|c| c == name)))
        })
        .map(|g| g.die)
}

/// Model numbers describe sold capacity. The open tools can expose a
/// larger physical fabric on some packages, without enforcing that limit.
pub(super) fn capacity_note(model: &str, package: &str) -> Option<String> {
    let die = machxo_die(model, package)?;
    fn density(s: &str) -> &str {
        s.rsplit('-').next().unwrap().trim_end_matches('U')
    }
    (density(model) != density(die)).then(|| format!(
        "{model} {package} uses {die}. Reported capacity is for the physical die. Check the smaller model's limits before hardware use."
    ))
}

fn speed(code: &str) -> &str {
    &code.rsplit_once('-').unwrap().1[..1]
}

fn variant(code: &str) -> &str {
    code.rsplit_once('-').unwrap().0
}

fn class(code: &str) -> &str {
    let base = code.strip_suffix("ES2").unwrap_or(code);
    &code[base.rfind(|c: char| c.is_ascii_digit()).unwrap() + 1..]
}

fn sample(code: &str) -> bool {
    code.ends_with("ES") || code.ends_with("ES2")
}

/// A full part selects exactly its own grade and suffix. The historical
/// explicit package override may move it only to a matching variant and grade.
pub(super) fn resolve(
    d: &DeviceRow,
    rest: &str,
    given: &str,
    package: Option<String>,
    grade: &str,
    installed: Option<&[String]>,
) -> Result<PartChoice, String> {
    let model = if rest.is_empty() {
        model_for_package(&d.device, package.as_deref().unwrap_or(""))
    } else {
        &d.device
    };
    let mut name = format!("{model}{}", rest.to_ascii_uppercase());
    if d.flow == "ecp5" && !rest.is_empty() {
        // Also accept compact numeric/package forms used by older projects.
        name = format!(
            "{model}-{}",
            rest.strip_prefix('-').unwrap_or(rest).to_ascii_uppercase()
        );
        if name.ends_with(|c: char| c.is_ascii_digit()) {
            name.push('C');
        }
    }
    let matches = || {
        groups()
            .iter()
            .filter(|g| g.model == model && d.packages.iter().any(|p| p == g.package))
    };
    let exact = matches().find(|g| g.codes.split(',').any(|code| code == name));
    if exact.is_none()
        && name != model
        && !matches().any(|g| g.codes.split(',').any(|code| variant(code) == name))
    {
        return Err(format!(
            "{given}: unsupported Lattice order code or missing packing IDCODE"
        ));
    }
    let pkg = package
        .or_else(|| exact.map(|g| g.package.to_owned()))
        .ok_or_else(|| {
            format!(
                "{} needs a package (--package), one of: {}",
                given,
                d.packages.join(", ")
            )
        })?;
    if exact.is_some() && !grade.is_empty() && grade != speed(&name) {
        return Err(format!("{given}: conflicting speed grade {grade}"));
    }
    if router_code(&name) != name && exact.is_some_and(|g| g.package != pkg) {
        return Err(format!("{given}: conflicting routing package {pkg}"));
    }
    let enabled =
        |code: &str| installed.is_none_or(|list| list.iter().any(|p| p == router_code(code)));
    let accepts = |code: &&str| {
        if let Some(original) = exact {
            if original.package == pkg {
                return *code == name && enabled(code);
            }
            // Retain temperature class and engineering-sample revision.
            return variant(code) == variant(&name)
                && speed(code) == speed(&name)
                && class(code) == class(&name)
                && enabled(code);
        }
        (name == model || variant(code) == name)
            && !sample(code)
            && (grade.is_empty() || speed(code) == grade)
            && enabled(code)
    };
    let chosen = matches().find(|g| g.package == pkg)
        .and_then(|g| g.codes.split(',').find(accepts))
        .ok_or_else(|| format!("No supported part of {given} in {pkg} at the requested speed or revision in this nextpnr"))?;
    let message = if let Some(order) = extension(chosen) {
        Some(format!("{chosen} uses {} with target IDCODE {}. Experimental shared-die timing estimate. No hardware or automotive qualification.", order.router, order.idcode.unwrap()))
    } else if chosen.starts_with(router_code(chosen)) && chosen != router_code(chosen) {
        Some(format!("{chosen} uses {}. The tape and reel suffix does not change the package or configuration.", router_code(chosen)))
    } else if router_code(chosen) != chosen {
        Some(format!("{chosen} uses {} as a shared-die routing and timing proxy. No automotive timing or hardware qualification.", router_code(chosen)))
    } else if chosen.ends_with("ES2") {
        Some(format!(
            "{chosen}: nextpnr emits the production Oxide IDCODE for ES2. No hardware validation."
        ))
    } else if chosen != name {
        Some(format!("Part: {chosen} selected for {given} in {pkg}"))
    } else {
        None
    };
    Ok(PartChoice {
        part: chosen.into(),
        package: pkg,
        speed: speed(chosen).into(),
        message,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::{catalog_part, resolve_device, resolve_part};
    use std::collections::HashSet;

    fn rows() -> Vec<DeviceRow> {
        let mut rows =
            crate::core::parse_device_table(include_str!("../../../lib/devices.tsv")).unwrap();
        extend(&mut rows);
        rows
    }

    #[test]
    fn every_new_model_and_package_has_a_checked_counter_image() {
        let original =
            crate::core::parse_device_table(include_str!("../../../lib/devices.tsv")).unwrap();
        let evidence = concat!(
            include_str!("../../../results/lattice-parts/counter.csv"),
            "\n",
            include_str!("../../../results/open-lattice/automotive.csv"),
            "\n",
            include_str!("../../../results/open-lattice/machxo.csv"),
            "
",
            include_str!("../../../results/open-lattice/extra.csv")
        );
        for g in groups() {
            if !original
                .iter()
                .any(|d| d.device == g.model && d.packages.iter().any(|p| p == g.package))
            {
                let first = g.codes.split(',').next().unwrap();
                let expected =
                    format!("{},{},{},{first},pass,pass,met,", g.model, g.die, g.package);
                assert!(
                    evidence.lines().any(|line| line.starts_with(&expected)),
                    "{first}"
                );
            }
        }
    }

    #[test]
    fn each_package_has_a_default_and_every_code_round_trips() {
        let rows = rows();
        for d in rows
            .iter()
            .filter(|d| supports(&d.flow) && d.flow != "ice40")
        {
            for pkg in &d.packages {
                let parts = codes(d, pkg);
                assert!(!parts.is_empty(), "{} {pkg}", d.device);
                assert_eq!(
                    resolve_part(d, "", &d.device, pkg, "", None).unwrap().part,
                    parts[0]
                );
            }
        }
        let mut seen = HashSet::new();
        let mut counts = [0; 3];
        for g in groups() {
            let (dev, _) = resolve_device(&rows, g.model).unwrap();
            let options = codes(dev, g.package);
            let default = resolve_part(dev, "", g.model, g.package, "", None).unwrap();
            assert_eq!(default.part, options[0]);
            assert!(!sample(&default.part));
            for code in options {
                let (d, rest) = resolve_device(&rows, &code.to_ascii_lowercase()).unwrap();
                assert_eq!(d.device, g.model);
                let item = catalog_part(d, &rest).unwrap().unwrap();
                assert_eq!(item.code, code);
                assert_eq!(item.package, g.package);
                assert_eq!(item.speed, speed(&code));
                assert!(seen.insert(code.clone()));
                if d.flow == "machxo2" {
                    assert_eq!(machxo_die(&code, ""), Some(g.die));
                    assert_eq!(machxo_die(g.model, g.package), Some(g.die));
                    counts[0] += 1;
                } else if d.flow == "nexus" {
                    counts[1] += 1;
                } else {
                    counts[2] += 1;
                }
            }
        }
        assert_eq!(counts, [939, 181, 196]);
    }

    #[test]
    fn ice40_published_codes_and_engineering_packages_round_trip() {
        let rows = rows();
        let mut seen = HashSet::new();
        for row in rows.iter().filter(|d| d.flow == "ice40") {
            for pkg in &row.packages {
                let basic = resolve_part(row, "", &row.device, pkg, "", None).unwrap();
                assert_eq!(basic.package, *pkg);
                assert_eq!(basic.part, row.device);
                for part in codes(row, pkg) {
                    let (d, rest) = resolve_device(&rows, &part.to_ascii_lowercase()).unwrap();
                    let choice = catalog_part(d, &rest).unwrap().unwrap();
                    assert_eq!(d.device, row.device);
                    assert_eq!(choice.code, part);
                    assert_eq!(choice.package, *pkg);
                    assert!(seen.insert(part));
                }
            }
        }
        assert_eq!(seen.len(), 112);
        for name in [
            "ICE40LP384-SG32TR50",
            "ICE40LP1K-CM36Z",
            "iCE5LP4K-CM36ITR9",
            "ICE40UP5K-SG48J",
        ] {
            let (d, rest) = resolve_device(&rows, name).unwrap();
            assert!(catalog_part(d, &rest).is_err(), "{name}");
        }
        let name = "ICE40LP1K-CM36A";
        let (d, rest) = resolve_device(&rows, name).unwrap();
        assert!(resolve_part(d, &rest, name, "CM36", "", None).is_err());
    }

    #[test]
    fn ice40_binned_capacity() {
        let mut usage = [crate::core::UtilItem {
            name: "ICESTORM_LC".into(),
            used: 3520,
            total: 7680,
            pct: 45,
        }];
        ice40_capacity("iCE40HX4K", &mut usage).unwrap();
        assert_eq!((usage[0].total, usage[0].pct), (3520, 100));
        usage[0].used += 1;
        assert!(ice40_capacity("iCE40HX4K", &mut usage).is_err());

        // The die has 32 block RAMs, the part is sold with 20: the message says so and names a part that fits.
        let ram = |model: &str, used| {
            let item = crate::core::UtilItem { name: "ICESTORM_RAM".into(), used, total: 32, pct: 0 };
            ice40_capacity(model, &mut [item])
        };
        assert!(ram("iCE40HX4K", 20).is_ok());
        assert_eq!(
            ram("iCE40HX4K", 21).unwrap_err(),
            "The design needs 21 block RAMs (EBR), but iCE40HX4K has 20. Choose a larger part, such as iCE40HX8K."
        );
        assert!(ram("iCE40UP3K", 21).unwrap_err().ends_with("such as iCE40UP5K."));
        assert!(ram("iCE40HX8K", 33).unwrap_err().ends_with("Choose a larger part, or make the design smaller."));

        // BUG-02: iCE40HX640 must be capped (640 LC, 8 EBR, 0 PLL) even though absent from open_lattice_ice40.tsv.
        let mut hx640 = [
            crate::core::UtilItem { name: "ICESTORM_LC".into(), used: 640, total: 1280, pct: 50 },
            crate::core::UtilItem { name: "ICESTORM_RAM".into(), used: 8, total: 16, pct: 50 },
            crate::core::UtilItem { name: "ICESTORM_PLL".into(), used: 0, total: 1, pct: 0 },
        ];
        ice40_capacity("iCE40HX640", &mut hx640).unwrap();
        assert_eq!((hx640[0].total, hx640[1].total, hx640[2].total), (640, 8, 0));
        hx640[0].used = 641;
        assert!(ice40_capacity("iCE40HX640", &mut hx640).is_err());
        hx640[0].used = 640;
        hx640[1].used = 9;
        assert!(ice40_capacity("iCE40HX640", &mut hx640).is_err());
        hx640[1].used = 8;
        hx640[2].used = 1;
        assert!(ice40_capacity("iCE40HX640", &mut hx640).is_err());

        // BUG-02: Binned EBR/DSP/SPRAM/PLL limits on iCE40UP3K (2800 LC, 20 EBR, 4 DSP, 4 SPRAM, 1 PLL).
        let mut up3k = [
            crate::core::UtilItem { name: "ICESTORM_LC".into(), used: 2800, total: 5280, pct: 53 },
            crate::core::UtilItem { name: "ICESTORM_RAM".into(), used: 20, total: 30, pct: 66 },
            crate::core::UtilItem { name: "ICESTORM_DSP".into(), used: 4, total: 8, pct: 50 },
            crate::core::UtilItem { name: "ICESTORM_SPRAM".into(), used: 4, total: 4, pct: 100 },
            crate::core::UtilItem { name: "ICESTORM_PLL".into(), used: 1, total: 1, pct: 100 },
        ];
        ice40_capacity("iCE40UP3K", &mut up3k).unwrap();
        assert_eq!((up3k[0].total, up3k[1].total, up3k[2].total), (2800, 20, 4));
        up3k[1].used = 21;
        assert!(ice40_capacity("iCE40UP3K", &mut up3k).is_err());
        up3k[1].used = 20;
        up3k[2].used = 5;
        assert!(ice40_capacity("iCE40UP3K", &mut up3k).is_err());
        up3k[2].used = 4;
        up3k[3].used = 5;
        assert!(ice40_capacity("iCE40UP3K", &mut up3k).is_err());

        // iCE5LP1K: 16 EBR, 2 DSP on u4k die (20 EBR, 4 DSP).
        let mut u1k = [
            crate::core::UtilItem { name: "ICESTORM_RAM".into(), used: 17, total: 20, pct: 85 },
        ];
        assert!(ice40_capacity("iCE5LP1K", &mut u1k).is_err());
        let mut u1k_dsp = [
            crate::core::UtilItem { name: "ICESTORM_DSP".into(), used: 3, total: 4, pct: 75 },
        ];
        assert!(ice40_capacity("iCE5LP1K", &mut u1k_dsp).is_err());
    }

    #[test]
    fn overlays_require_the_reviewed_router_target() {
        let rows = rows();
        for item in overlays() {
            let (row, rest) = resolve_device(&rows, item.part).unwrap();
            let installed = [item.router.to_string()];
            let choice = resolve_part(row, &rest, item.part, "", "", Some(&installed)).unwrap();
            assert_eq!(choice.part, item.part);
            assert_eq!(choice.package, item.package);
            assert_eq!(router_code(&choice.part), item.router);
            if row.flow != "nexus" {
                assert_eq!(machxo_die(&row.device, item.package), Some(item.die));
                assert_eq!(machxo_die(item.part, ""), Some(item.die));
            }
            let reel = item.part.starts_with(item.router);
            assert!(choice.message.unwrap().contains(if reel {
                "tape and reel"
            } else {
                "automotive"
            }));
            assert!(resolve_part(row, &rest, item.part, "", "", Some(&[])).is_err());
            assert!(resolve_part(row, &rest, item.part, "", "0", None).is_err());
            if let Some(pkg) = row.packages.iter().find(|p| *p != item.package) {
                assert!(resolve_part(row, &rest, item.part, pkg, "", None).is_err());
            }
        }
    }

    #[test]
    fn defaults_follow_physical_package_and_database() {
        let rows = rows();
        for (name, package, expected, die) in [
            (
                "LCMXO2-640",
                "TQFP144",
                "LCMXO2-640UHC-6TG144C",
                "LCMXO2-1200",
            ),
            (
                "LCMXO2-1200U",
                "FTBGA256",
                "LCMXO2-1200UHC-6FTG256C",
                "LCMXO2-2000",
            ),
            (
                "LCMXO3L-1300",
                "CABGA256",
                "LCMXO3L-1300C-6BG256C",
                "LCMXO3-2100",
            ),
            (
                "LCMXO3L-1300",
                "CSFBGA121",
                "LCMXO3L-1300E-6MG121C",
                "LCMXO3-1300",
            ),
            (
                "LCMXO3L-640",
                "CSFBGA121",
                "LCMXO3L-640E-6MG121C",
                "LCMXO3-1300",
            ),
            (
                "LAMXO3D-9400",
                "WLCSP69",
                "LAMXO3D-9400HE-6UTG69E",
                "LCMXO3D-9400",
            ),
        ] {
            let (d, rest) = resolve_device(&rows, name).unwrap();
            assert_eq!(
                resolve_part(d, &rest, name, package, "", None)
                    .unwrap()
                    .part,
                expected
            );
            assert_eq!(machxo_die(name, package), Some(die));
        }
        let (d, rest) = resolve_device(&rows, "um5g-45k").unwrap();
        assert_eq!(
            resolve_part(d, &rest, "um5g-45k", "BG381", "", None)
                .unwrap()
                .speed,
            "8"
        );
        assert!(resolve_part(d, &rest, "um5g-45k", "BG381", "6", None).is_err());
    }

    #[test]
    fn invalid_orders_mismatched_revisions_and_missing_parts_are_refused() {
        let rows = rows();
        for name in [
            "LFE5U-25F-9BG381C",
            "LFE5U-25F-6BG381Cjunk",
            "LFE5U-25F--6BG381I",
            "LCMXO2-1200HC-6FTG256C",
            "LCMXO3LF-2100C-6MG121C",
            "LAMXO3D-9400HC-6BG400E",
            "LIFCL-17-7SG72IES",
            "LFD2NX-40-8BG256CES",
            "LIFCL-40-7BG400J",
        ] {
            let (d, rest) = resolve_device(&rows, name).unwrap();
            assert!(catalog_part(d, &rest).is_err(), "{name}");
            assert!(
                resolve_part(d, &rest, name, "", "", None).is_err(),
                "{name}"
            );
        }
        let name = "LCMXO3L-640E-6MG121I";
        let (d, rest) = resolve_device(&rows, name).unwrap();
        let installed = ["LCMXO3L-640E-5MG121C".to_string()];
        assert!(resolve_part(d, &rest, name, "", "", Some(&installed)).is_err());
        assert!(resolve_part(d, &rest, name, "", "5", None).is_err());
        assert!(resolve_part(d, &rest, name, "MG121junk", "", None).is_err());
    }
}
