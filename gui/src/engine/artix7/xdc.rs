// SPDX-License-Identifier: MPL-2.0
//! Data-only XDC reader. No Tcl evaluation: unsupported commands must not
//! silently disappear from a physical build.
use super::*;

fn insert<T: PartialEq>(map: &mut BTreeMap<String, T>, key: &str, value: T) -> Result<(), String> {
    if map.get(key).is_some_and(|old| *old != value) {
        return Err(format!("Conflicting assignments for {key}"));
    }
    map.insert(key.to_owned(), value);
    Ok(())
}

fn statement(c: &mut ParsedConstraints, line: &str) -> Result<(), String> {
    let (cmd, arg) = line
        .split_once("[get_ports")
        .ok_or("Expected [get_ports name]")?;
    let port = arg
        .trim()
        .strip_suffix(']')
        .ok_or("Incomplete get_ports")?
        .trim();
    let port = port
        .strip_prefix('{')
        .and_then(|s| s.strip_suffix('}'))
        .unwrap_or(port)
        .trim();
    if port.is_empty()
        || !port
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_$.[]".contains(&b))
    {
        return Err(format!("Expected a single literal port name, got '{port}'"));
    }
    let cmd = cmd.trim();
    if let Some(args) = cmd.strip_prefix("set_property ") {
        let args = args.trim();
        let body = if let Some(dict) = args.strip_prefix("-dict") {
            dict.trim()
                .strip_prefix('{')
                .and_then(|s| s.strip_suffix('}'))
                .ok_or("Expected -dict { KEY VALUE ... }")?
        } else {
            args
        };
        let mut parts = body.split_whitespace().peekable();
        if parts.peek().is_none() {
            return Err("Empty pin assignment".into());
        }
        while let Some(k) = parts.next() {
            let v = parts.next().ok_or("Missing property value")?;
            if !v.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
                return Err(format!("Invalid property value {v}"));
            }
            match k {
                "PACKAGE_PIN" | "LOC" => insert(&mut c.pins, port, v.to_ascii_uppercase())?,
                "IOSTANDARD" => insert(&mut c.io_types, port, v.to_ascii_uppercase())?,
                "DRIVE" | "SLEW" | "PULLTYPE" | "PULLUP" | "PULLDOWN" | "KEEPER" => {
                    let (key, value) = match (k, v.to_ascii_uppercase().as_str()) {
                        ("DRIVE", "4" | "8" | "12" | "16" | "24")
                        | ("SLEW", "SLOW" | "FAST")
                        | ("PULLTYPE", "NONE" | "PULLUP" | "PULLDOWN" | "KEEPER") => {
                            (k, v.to_ascii_uppercase())
                        }
                        ("PULLUP" | "PULLDOWN" | "KEEPER", "TRUE" | "1") => {
                            ("PULLTYPE", k.to_owned())
                        }
                        _ => return Err(format!("Unsupported XDC {k} value '{v}' on {port}")),
                    };
                    insert(c.xdc_io.entry(port.into()).or_default(), key, value)
                        .map_err(|e| format!("{e} on {port}"))?;
                }
                _ => return Err(format!("Unsupported XDC property {k}")),
            }
        }
    } else if let Some(args) = cmd.strip_prefix("create_clock ") {
        let normalized = args.replace(['{', '}'], " ");
        let mut args = normalized.split_whitespace();
        let mut period = None;
        let mut edges = None;
        while let Some(flag) = args.next() {
            match flag {
                "-period" => period = args.next().and_then(|v| v.parse::<f64>().ok()),
                "-name" => {
                    args.next().ok_or("Missing clock name")?;
                }
                "-add" => {}
                "-waveform" => {
                    let mut edge = || {
                        args.next()
                            .and_then(|v| v.parse::<f64>().ok())
                            .ok_or("Invalid clock waveform")
                    };
                    edges = Some((edge()?, edge()?));
                }
                _ => return Err(format!("Unsupported clock option {flag}")),
            }
        }
        let period = period
            .filter(|n| n.is_finite() && *n > 0.)
            .ok_or("Positive clock period required")?;
        if edges.is_some_and(|(a, b)| a != 0. || !b.is_finite() || (b * 2. - period).abs() > 1e-6) {
            return Err("Only a 50% duty cycle starting at zero is supported".into());
        }
        insert(&mut c.clocks, port, 1000. / period)?;
    } else {
        return Err(format!("Unsupported XDC statement {cmd}"));
    }
    Ok(())
}

pub fn parse(text: &str) -> ParsedConstraints {
    let mut c = ParsedConstraints::default();
    for (line_no, line) in text.lines().enumerate() {
        let line = line
            .split('#')
            .next()
            .unwrap_or("")
            .trim()
            .trim_end_matches(';')
            .trim();
        if line.is_empty() {
            continue;
        }
        if let Err(e) = statement(&mut c, line) {
            c.notes.push(format!("XDC line {}: {e}", line_no + 1));
        }
    }
    c
}

pub fn write(c: &ParsedConstraints) -> String {
    let mut text = String::new();
    for (port, pin) in &c.pins {
        text.push_str(&format!(
            "set_property PACKAGE_PIN {pin} [get_ports {{{port}}}]\n"
        ));
        if let Some(standard) = c.io_types.get(port) {
            text.push_str(&format!(
                "set_property IOSTANDARD {standard} [get_ports {{{port}}}]\n"
            ));
        }
    }
    for (port, props) in &c.xdc_io {
        for (key, value) in props {
            text.push_str(&format!(
                "set_property {key} {value} [get_ports {{{port}}}]\n"
            ));
        }
    }
    for (name, mhz) in &c.clocks {
        if *mhz > 0. {
            text.push_str(&format!(
                "create_clock -period {:.9} [get_ports {{{name}}}]\n",
                1000. / mhz
            ));
        }
    }
    text
}

pub fn package_pins(path: &Path) -> Result<Vec<(String, String, String)>, String> {
    let mut pins = Vec::new();
    let data =
        fs::read_to_string(path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
    for line in data.lines().skip(1) {
        let mut columns = line.split(',');
        if let (Some(pin), Some(bank), Some(site), Some(_), Some(function)) = (
            columns.next(),
            columns.next(),
            columns.next(),
            columns.next(),
            columns.next(),
        ) {
            if site.starts_with("IOB_") && function.starts_with("IO_") {
                pins.push((pin.into(), bank.into(), function.into()));
            }
        }
    }
    if pins.is_empty() {
        return Err(format!("No user I/O found in {}", path.display()));
    }
    Ok(pins)
}

// The OpenXC7 IOB33 packer and Project X-Ray feature table agree on
// these combinations. Never silently ignore output options on an input.
fn validate_io(c: &ParsedConstraints, ports: &CheckPorts) -> Result<(), String> {
    for (port, props) in &c.xdc_io {
        let standard = c
            .io_types
            .get(port)
            .ok_or_else(|| format!("No IOSTANDARD for {port}"))?;
        if !matches!(
            standard.as_str(),
            "LVCMOS12" | "LVCMOS15" | "LVCMOS18" | "LVCMOS25" | "LVCMOS33" | "LVTTL"
        ) {
            return Err(format!("DRIVE, SLEW and PULLTYPE on {port} require a supported single-ended LVCMOS or LVTTL standard, found {standard}"));
        }
        if props.contains_key("DRIVE") || props.contains_key("SLEW") {
            let base = port.split('[').next().unwrap_or(port);
            if !ports.outputs.iter().any(|(name, _)| name == base)
                && !ports.inouts.iter().any(|name| name == base)
            {
                return Err(format!(
                    "DRIVE and SLEW require an output or bidirectional port, found {port}"
                ));
            }
        }
        if let Some(ma) = props.get("DRIVE") {
            let allowed = match ma.as_str() {
                "4" | "8" | "12" => true,
                "16" => standard != "LVCMOS12",
                "24" => matches!(standard.as_str(), "LVCMOS18" | "LVTTL"),
                _ => false,
            };
            if !allowed {
                return Err(format!("Unsupported DRIVE {ma} for {standard} on {port}"));
            }
        }
    }
    Ok(())
}

pub(in crate::engine) fn prepare(
    tools: &Tools,
    c: &mut ParsedConstraints,
    ports: &PortList,
    directions: &CheckPorts,
    clock: &str,
    freq: f64,
    trial: bool,
) -> Result<(), String> {
    if !c.notes.is_empty() {
        return Err(c.notes.join("\n"));
    }
    let names: Vec<_> = ports
        .iter()
        .flat_map(|(port, width)| {
            (0..*width).map(move |i| {
                if *width == 1 {
                    port.clone()
                } else {
                    format!("{port}[{i}]")
                }
            })
        })
        .collect();
    for port in c
        .pins
        .keys()
        .chain(c.io_types.keys())
        .chain(c.xdc_io.keys())
        .chain(c.clocks.keys())
    {
        if !names.contains(port) {
            return Err(format!(
                "XDC port {port} does not exist on the synthesized top"
            ));
        }
    }
    let mut avail = package_pins(&tools.pins)?;
    // Only HR banks support the 3.3 V trial default. HP pads require
    // compatible low-voltage standards, including when bound explicitly.
    let package = fs::read_to_string(&tools.pins).map_err(|e| e.to_string())?;
    let hp: HashSet<_> = package.lines().filter_map(|line| {
        let mut cols = line.split(',');
        let pin = cols.next()?;
        cols.nth(2)?.contains("IOB18").then_some(pin)
    }).collect();
    // The HP single-site boundary tile can lack a valid input-bank
    // configuration word. Use a regular free HP input when possible.
    let single_hp: HashSet<_> = package.lines().filter_map(|line| {
        let mut cols = line.split(',');
        let pin = cols.next()?;
        cols.nth(2)?.starts_with("RIOB18_SING_").then_some(pin)
    }).collect();
    avail.sort_by_key(|(pin, _, _)| hp.contains(pin.as_str()));
    let mut assigned = HashSet::new();
    for (port, pin) in &c.pins {
        if !avail.iter().any(|a| a.0 == *pin) {
            return Err(format!("{pin} is not a user I/O on {}", tools.part));
        }
        if !assigned.insert(pin.clone()) {
            return Err(format!("Pin {pin} assigned more than once ({port})"));
        }
    }
    if c.clocks.len() > 1 {
        return Err("Multiple XDC clocks require independent timing targets".into());
    }
    if let Some((name, mhz)) = c.clocks.first_key_value() {
        if (*mhz - freq).abs() > 0.001 {
            return Err(format!("Clock {name} requests {mhz:.3} MHz. Match the project's {freq:.3} MHz target to the XDC period."));
        }
    } else if !clock.is_empty() && freq > 0.0 {
        c.clocks.insert(clock.into(), freq);
    }
    let mut names = names;
    names.sort_by_key(|n| !c.clocks.contains_key(n));
    for name in names {
        if !c.pins.contains_key(&name) {
            if !trial {
                return Err(format!(
                    "No PACKAGE_PIN for {name}. Assign every pin or use a trial build."
                ));
            }
            let base = name.split('[').next().unwrap_or(&name);
            let input = !directions.outputs.iter().any(|(n, _)| n == base);
            let pin = avail
                .iter()
                .filter(|(p, _, func)| {
                    !assigned.contains(p)
                        && (!hp.contains(p.as_str()) || c.io_types.get(&name).is_none_or(|s|
                            matches!(s.as_str(), "LVCMOS12" | "LVCMOS15" | "LVCMOS18")))
                        && (!c.clocks.contains_key(&name)
                            || func.contains("MRCC")
                            || func.contains("SRCC"))
                })
                .min_by_key(|(pin, _, _)| input && single_hp.contains(pin.as_str()))
                .ok_or_else(|| format!("No free compatible pin for {name}"))?
                .0
                .clone();
            assigned.insert(pin.clone());
            c.pins.insert(name.clone(), pin);
        }
        if !c.io_types.contains_key(&name) {
            if !trial {
                return Err(format!(
                    "No IOSTANDARD for {name}. Specify the board's electrical standard."
                ));
            }
            let standard = if hp.contains(c.pins[&name].as_str()) { "LVCMOS18" } else { "LVCMOS33" };
            c.io_types.insert(name.clone(), standard.into());
        }
        if hp.contains(c.pins[&name].as_str())
            && matches!(c.io_types[&name].as_str(), "LVTTL" | "LVCMOS33" | "LVCMOS25")
        {
            return Err(format!("{} is not supported on high-performance pin {} ({name})", c.io_types[&name], c.pins[&name]));
        }
    }
    validate_io(c, directions)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn digilent_style_and_scalar_assignments() {
        let c = parse(
            "set_property -dict { PACKAGE_PIN W5 IOSTANDARD LVCMOS33 } [get_ports clk]\n\
            create_clock -add -name sys -period 10 -waveform {0 5} [get_ports clk]\n\
            set_property PACKAGE_PIN V17 [get_ports {sw[0]}]",
        );
        assert!(c.notes.is_empty());
        assert_eq!(c.clocks["clk"], 100.);
        assert_eq!(c.io_types["clk"], "LVCMOS33");
        assert_eq!(parse(&write(&c)).pins["sw[0]"], "V17");
    }

    #[test]
    fn electrical_settings_round_trip_and_reject_unsupported_combinations() {
        let ports = CheckPorts {
            inputs: vec![("rst".into(), 1)],
            outputs: vec![("led".into(), 8)],
            inouts: vec!["gpio".into()],
            ..Default::default()
        };
        let text = "set_property -dict {PACKAGE_PIN U16 IOSTANDARD LVCMOS33 DRIVE 4 SLEW fast} [get_ports {led[0]}]\n\
                    set_property -dict {PACKAGE_PIN U18 IOSTANDARD LVCMOS33 PULLUP true} [get_ports rst]\n\
                    set_property -dict {PACKAGE_PIN U19 IOSTANDARD LVTTL PULLTYPE KEEPER DRIVE 24} [get_ports gpio]";
        let parsed = parse(text);
        assert!(parsed.notes.is_empty());
        assert_eq!(parsed.xdc_io["rst"]["PULLTYPE"], "PULLUP");
        assert_eq!(parsed.xdc_io["led[0]"]["SLEW"], "FAST");
        assert_eq!(parsed.xdc_io, parse(&write(&parsed)).xdc_io);
        validate_io(&parsed, &ports).unwrap();
        for suffix in [
            "DRIVE 0",
            "DRIVE 4 DRIVE 8",
            "SLEW HIGH",
            "PULLTYPE FLOAT",
            "PULLDOWN true PULLUP true",
        ] {
            assert!(
                !parse(&format!("set_property -dict {{{suffix}}} [get_ports rst]"))
                    .notes
                    .is_empty()
            );
        }
        for (name, props) in [
            ("rst", "IOSTANDARD LVCMOS33 DRIVE 4"),
            ("rst", "IOSTANDARD LVCMOS33 SLEW SLOW"),
            ("led[1]", "IOSTANDARD LVCMOS12 DRIVE 16"),
            ("gpio", "IOSTANDARD LVCMOS33 DRIVE 24"),
            ("gpio", "IOSTANDARD LVDS_25 SLEW FAST"),
        ] {
            let parsed = parse(&format!(
                "set_property -dict {{{props}}} [get_ports {name}]"
            ));
            assert!(parsed.notes.is_empty());
            assert!(validate_io(&parsed, &ports).is_err());
        }
        assert!(
            !parse("create_clock -period 10 -waveform {0 NaN} [get_ports clk]")
                .notes
                .is_empty()
        );
    }

    #[test]
    fn conflicting_or_nonliteral_constraints_are_diagnosed() {
        for line in ["set_property PACKAGE_PIN V17 [get_ports clk]\nset_property PACKAGE_PIN W5 [get_ports clk]",
                     "set_false_path -from [get_ports clk]", "set_property IOSTANDARD LVCMOS33 [get_ports {x[*]}]",
                     "create_clock -period NaN [get_ports clk]", "source file.tcl"]{
            assert!(!parse(line).notes.is_empty(),"{line}");
        }
    }
}
