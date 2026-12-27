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
                        ("DRIVE", "2" | "4" | "6" | "8" | "12" | "16" | "24")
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

/// Nominal supply (VCCO, in mV) of the 7-series I/O standards (UG471 v1.10, table 1-55).
fn nominal_mv(standard: &str) -> Option<u16> {
    Some(match standard.strip_prefix("DIFF_").unwrap_or(standard) {
        "LVCMOS12" | "HSUL_12" | "HSUL_12_DCI" | "HSTL_I_12" | "SSTL12" | "SSTL12_DCI"
        | "SSTL12_T_DCI" => 1200,
        "SSTL135" | "SSTL135_R" | "SSTL135_DCI" | "SSTL135_T_DCI" => 1350,
        "LVCMOS15" | "HSTL_I" | "HSTL_II" | "HSTL_I_DCI" | "HSTL_II_DCI" | "HSTL_II_T_DCI"
        | "SSTL15" | "SSTL15_R" | "SSTL15_DCI" | "SSTL15_T_DCI" | "LVDCI_15" | "LVDCI_DV2_15"
        | "HSLVDCI_15" => 1500,
        "LVCMOS18" | "LVDS" | "HSTL_I_18" | "HSTL_II_18" | "HSTL_I_DCI_18" | "HSTL_II_DCI_18"
        | "HSTL_II_T_DCI_18" | "SSTL18_I" | "SSTL18_II" | "SSTL18_I_DCI" | "SSTL18_II_DCI"
        | "SSTL18_II_T_DCI" | "LVDCI_18" | "LVDCI_DV2_18" | "HSLVDCI_18" | "MOBILE_DDR" => 1800,
        "LVCMOS25" | "LVDS_25" | "BLVDS_25" | "MINI_LVDS_25" | "PPDS_25" | "RSDS_25" => 2500,
        "LVCMOS33" | "LVTTL" | "TMDS_33" | "PCI33_3" => 3300,
        _ => return None,
    })
}

fn drives(port: &str, ports: &CheckPorts) -> bool {
    let base = port.split('[').next().unwrap_or(port);
    ports.outputs.iter().any(|(name, _)| name == base) || ports.inouts.iter().any(|name| name == base)
}

fn reads(port: &str, ports: &CheckPorts) -> bool {
    let base = port.split('[').next().unwrap_or(port);
    !ports.outputs.iter().any(|(name, _)| name == base)
}

const SUPPLY: &str = "supply";
const REFERENCE: &str = "input reference";

/// The voltages each bank needs so far, with the port that asked for them first.
#[derive(Default)]
struct Banks(HashMap<(String, &'static str), (u16, String)>);

impl Banks {
    /// What `port` needs from its bank (UG471, table 1-55). Outputs need their nominal supply, and
    /// so do LVCMOS, LVTTL, PCI, mobile DDR and DCI inputs. Every other input accepts any supply:
    /// OpenXC7 never turns DIFF_TERM on. SSTL, HSTL and HSUL inputs share the reference of the bank.
    fn needs(
        port: &str,
        standard: &str,
        ports: &CheckPorts,
    ) -> Result<Vec<(&'static str, u16)>, String> {
        let mv = nominal_mv(standard)
            .ok_or_else(|| format!("{standard} on {port} is not a 7-series I/O standard"))?;
        let starts = |names: &[&str]| names.iter().any(|name| standard.starts_with(name));
        let supplied = starts(&["LVCMOS", "LVTTL", "PCI33", "MOBILE_DDR", "DIFF_MOBILE_DDR"])
            || standard.contains("DCI") && !starts(&["HSLVDCI"]);
        let mut needs = Vec::new();
        if supplied || drives(port, ports) {
            needs.push((SUPPLY, mv));
        }
        if reads(port, ports) && starts(&["SSTL", "HSTL", "HSUL", "HSLVDCI"]) {
            needs.push((REFERENCE, mv / 2));
        }
        Ok(needs)
    }

    /// Says why `port` cannot use `standard` in this bank.
    fn check(
        &self,
        bank: &str,
        hp: bool,
        port: &str,
        standard: &str,
        ports: &CheckPorts,
    ) -> Result<(), String> {
        let needs = Self::needs(port, standard, ports)?;
        // The 2.5 V and 3.3 V standards, mobile DDR and the _R variants exist only in HR banks.
        if hp
            && (nominal_mv(standard) > Some(1800)
                || standard.contains("MOBILE_DDR")
                || standard.ends_with("_R"))
        {
            return Err(format!(
                "{standard} on {port} is not available in bank {bank}, a high-performance bank (1.8 V at most)"
            ));
        }
        for (what, mv) in needs {
            match self.0.get(&(bank.to_owned(), what)) {
                Some((other, first)) if *other != mv => {
                    let volts = |mv: u16| f64::from(mv) / 1000.;
                    return Err(format!(
                        "Bank {bank} has one {what} voltage, but {first} needs {} V and {port} ({standard}) needs {} V. Move one of them to another bank or change its IOSTANDARD",
                        volts(*other),
                        volts(mv)
                    ));
                }
                _ => {}
            }
        }
        Ok(())
    }

    fn add(
        &mut self,
        bank: &str,
        hp: bool,
        port: &str,
        standard: &str,
        ports: &CheckPorts,
    ) -> Result<(), String> {
        self.check(bank, hp, port, standard, ports)?;
        for (what, mv) in Self::needs(port, standard, ports)? {
            self.0
                .entry((bank.to_owned(), what))
                .or_insert_with(|| (mv, format!("{port} ({standard})")));
        }
        Ok(())
    }

    fn supply(&self, bank: &str) -> Option<u16> {
        self.0.get(&(bank.to_owned(), SUPPLY)).map(|(mv, _)| *mv)
    }
}

// The OpenXC7 IOB33/IOB18 packers and UG471 agree on these combinations.
// Never silently ignore output options on an input or illegal HP/HR drive currents.
fn validate_io(
    c: &ParsedConstraints,
    ports: &CheckPorts,
    hp: &HashSet<&str>,
) -> Result<(), String> {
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
        let is_hp = c.pins.get(port).is_some_and(|p| hp.contains(p.as_str()));
        if (props.contains_key("DRIVE") || props.contains_key("SLEW")) && !drives(port, ports) {
            return Err(format!(
                "DRIVE and SLEW require an output or bidirectional port, found {port}"
            ));
        }
        if let Some(ma) = props.get("DRIVE") {
            // UG471, table 1-8. The X-Ray database has a feature for each of these strengths.
            let allowed: &[&str] = match (standard.as_str(), is_hp) {
                ("LVCMOS12", true) => &["2", "4", "6", "8"],
                ("LVCMOS15" | "LVCMOS18", true) => &["2", "4", "6", "8", "12", "16"],
                ("LVCMOS12", false) => &["4", "8", "12"],
                ("LVCMOS15" | "LVCMOS25" | "LVCMOS33", false) => &["4", "8", "12", "16"],
                ("LVCMOS18" | "LVTTL", false) => &["4", "8", "12", "16", "24"],
                _ => &[],
            };
            if !allowed.contains(&ma.as_str()) {
                return Err(format!(
                    "Unsupported DRIVE {ma} for {standard} on {port}. A {} pin accepts {} mA",
                    if is_hp { "high-performance" } else { "high-range" },
                    allowed.join(", ")
                ));
            }
        }
    }
    Ok(())
}

/// The standard of a trial port without one. LVCMOS works in both directions and always has an
/// output driver, unlike the standard of a neighbour such as a differential clock.
fn lvcmos(supply: Option<u16>, hp: bool) -> Option<String> {
    match supply.unwrap_or(if hp { 1800 } else { 3300 }) {
        1350 => None,
        mv => Some(format!("LVCMOS{}", mv / 100)),
    }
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
    // Single pass over package_pins.csv for pin/bank/function + HP/single-HP flags.
    let package = fs::read_to_string(&tools.pins)
        .map_err(|e| format!("Cannot read {}: {e}", tools.pins.display()))?;
    let mut avail: Vec<(String, String, String)> = Vec::new();
    let mut hp: HashSet<&str> = HashSet::new();
    let mut single_hp: HashSet<&str> = HashSet::new();
    for line in package.lines().skip(1) {
        let mut cols = line.split(',');
        if let (Some(pin), Some(bank), Some(site), Some(tile), Some(function)) = (
            cols.next(),
            cols.next(),
            cols.next(),
            cols.next(),
            cols.next(),
        ) {
            if tile.contains("IOB18") {
                hp.insert(pin);
            }
            if tile.starts_with("RIOB18_SING_") {
                single_hp.insert(pin);
            }
            if site.starts_with("IOB_") && function.starts_with("IO_") {
                avail.push((pin.into(), bank.into(), function.into()));
            }
        }
    }
    if avail.is_empty() {
        return Err(format!("No user I/O found in {}", tools.pins.display()));
    }
    avail.sort_by_key(|(pin, _, _)| hp.contains(pin.as_str()));
    let pin_bank: HashMap<&str, &str> = avail
        .iter()
        .map(|(pin, bank, _)| (pin.as_str(), bank.as_str()))
        .collect();
    let mut assigned = HashSet::new();
    let mut banks = Banks::default();
    for (port, pin) in &c.pins {
        let bank = pin_bank
            .get(pin.as_str())
            .ok_or_else(|| format!("{pin} is not a user I/O on {}", tools.part))?;
        if !assigned.insert(pin.clone()) {
            return Err(format!("Pin {pin} assigned more than once ({port})"));
        }
        if let Some(standard) = c.io_types.get(port) {
            banks.add(bank, hp.contains(pin.as_str()), port, standard, directions)?;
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
            let input = reads(&name, directions);
            let standard = c.io_types.get(&name);
            let mut reason = None;
            let pin = avail
                .iter()
                .filter(|(p, _, func)| {
                    !assigned.contains(p)
                        && (!c.clocks.contains_key(&name)
                            || func.contains("MRCC")
                            || func.contains("SRCC"))
                })
                .filter(|(p, bank, _)| match standard {
                    Some(s) => banks
                        .check(bank, hp.contains(p.as_str()), &name, s, directions)
                        .map_err(|e| reason = Some(e))
                        .is_ok(),
                    None => lvcmos(banks.supply(bank), hp.contains(p.as_str())).is_some(),
                })
                .min_by_key(|(pin, _, _)| input && single_hp.contains(pin.as_str()))
                .map(|(pin, _, _)| pin.clone())
                .ok_or_else(|| {
                    let reason = reason.map(|e| format!(". {e}")).unwrap_or_default();
                    format!("No free compatible pin for {name}{reason}")
                })?;
            assigned.insert(pin.clone());
            c.pins.insert(name.clone(), pin);
        }
        let pin = c.pins[&name].as_str();
        let (bank, is_hp) = (pin_bank[pin], hp.contains(pin));
        if !c.io_types.contains_key(&name) {
            if !trial {
                return Err(format!(
                    "No IOSTANDARD for {name}. Specify the board's electrical standard."
                ));
            }
            let standard = lvcmos(banks.supply(bank), is_hp).ok_or_else(|| format!(
                "No IOSTANDARD for {name}. The other ports of bank {bank} need 1.35 V, and no LVCMOS standard uses that voltage."
            ))?;
            c.io_types.insert(name.clone(), standard);
        }
        banks.add(bank, is_hp, &name, &c.io_types[&name], directions)?;
    }
    validate_io(c, directions, &hp)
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
        validate_io(&parsed, &ports, &HashSet::new()).unwrap();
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
            ("led[1]", "IOSTANDARD LVCMOS18 DRIVE 2"),
            ("led[1]", "IOSTANDARD LVCMOS18 DRIVE 6"),
            ("gpio", "IOSTANDARD LVCMOS33 DRIVE 24"),
            ("gpio", "IOSTANDARD LVDS_25 SLEW FAST"),
        ] {
            let parsed = parse(&format!(
                "set_property -dict {{{props}}} [get_ports {name}]"
            ));
            assert!(parsed.notes.is_empty());
            assert!(validate_io(&parsed, &ports, &HashSet::new()).is_err());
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

    /// Runs `prepare` on a package made from the repository's bank tables. `hp` lists its
    /// high-performance banks. Ports starting with `o` are outputs, the others inputs.
    fn assign(device: &str, package: &str, hp: &[&str], ports: &[(&str, usize)], xdc: &str, trial: bool) -> Result<ParsedConstraints, String> {
        static NEXT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let banks = crate::core::artix_io_banks(device, package);
        assert!(!banks.is_empty(), "no bank table for {device} {package}");
        let mut table = "pin,bank,site,tile,pin_function\n".to_owned();
        for (bank, pins) in banks {
            let tile = if hp.contains(&bank) { "RIOB18_X1Y1" } else { "LIOB33_X0Y1" };
            for pin in pins.split(',') {
                table.push_str(&format!("{pin},{bank},IOB_X0Y1,{tile},IO_L12P_T1_MRCC_{bank}\n"));
            }
        }
        let id = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let pins = std::env::temp_dir().join(format!("fpgaflow_xdc_{}_{id}.csv", std::process::id()));
        fs::write(&pins, table).unwrap();
        let tools = Tools {
            delay_key: None, pnr: PathBuf::new(), router_detail: "", chipdb_override: None, pins,
            pack: PathBuf::new(), part: format!("{device}{package}"), db: PathBuf::new(), root: PathBuf::new(),
        };
        let ports: PortList = ports.iter().map(|(name, width)| (name.to_string(), *width)).collect();
        let (outputs, inputs) = ports.iter().cloned().partition(|(name, _)| name.starts_with('o'));
        let directions = CheckPorts { inputs, outputs, ..Default::default() };
        let mut c = parse(xdc);
        assert!(c.notes.is_empty(), "{:?}", c.notes);
        let mhz = c.clocks.values().next().copied().unwrap_or(0.);
        let result = prepare(&tools, &mut c, &ports, &directions, "", mhz, trial);
        fs::remove_file(&tools.pins).unwrap();
        result.map(|()| c)
    }

    fn pin(port: &str, pin: &str, standard: &str) -> String {
        format!("set_property -dict {{PACKAGE_PIN {pin} IOSTANDARD {standard}}} [get_ports {{{port}}}]\n")
    }

    #[test]
    fn every_series7_board_preset_passes_the_bank_rules() {
        use crate::workspace::{generate_project_files, ProjectLang, ProjectTemplate, BOARD_PRESETS};
        let mut checked = Vec::new();
        for board in BOARD_PRESETS.iter().filter(|b| crate::workspace::constraints_ext(b.flow) == "xdc") {
            let device = board.device.to_ascii_uppercase();
            let device = device.split(board.package).next().unwrap();
            let hp: &[&str] = match device {
                "XC7K325T" => &["32", "33", "34"],
                "XC7Z045" => &["33", "34", "35"],
                _ => &[],
            };
            for template in [ProjectTemplate::Blinky, ProjectTemplate::UartHello] {
                let files = generate_project_files("demo", &board.target(), template, ProjectLang::Verilog);
                let xdc = files.iter().find(|(name, _)| name == "demo.xdc").unwrap().1.replace("led[", "oled[").replace("uart_tx", "o_tx");
                let given = parse(&xdc);
                let leds = given.pins.keys().filter(|name| name.starts_with("oled[")).count();
                let mut ports = vec![("clk", 1), ("oled", leds)];
                ports.extend(["clk_n", "o_tx"].into_iter().filter(|name| given.pins.contains_key(*name)).map(|name| (name, 1)));
                let c = assign(device, board.package, hp, &ports, &xdc, false).unwrap_or_else(|e| panic!("{}: {e}", board.id));
                assert_eq!((c.pins, c.io_types), (given.pins, given.io_types), "{}", board.id);
            }
            checked.push(board.id);
        }
        assert!(checked.contains(&"kc705") && checked.len() >= 33, "{checked:?}");
    }

    #[test]
    fn inputs_that_accept_any_supply_share_a_bank_and_the_others_do_not() {
        // A16, A17 and A14 are in bank 16 of this package, V17 and U16 in bank 14.
        let hr = |a: (&str, &str), b: (&str, &str)| assign("XC7A35T", "CPG236", &[], &[(a.0, 1), (b.0, 1)], &(pin(a.0, "A16", a.1) + &pin(b.0, "A14", b.1)), false);
        for standard in ["LVDS_25", "MINI_LVDS_25", "TMDS_33", "SSTL135", "SSTL15", "HSTL_I", "HSTL_I_18", "DIFF_SSTL15", "HSUL_12"] {
            hr(("i", standard), ("o", "LVCMOS33")).unwrap_or_else(|e| panic!("{standard}: {e}"));
        }
        hr(("i", "LVTTL"), ("o", "LVCMOS33")).unwrap();
        hr(("i", "LVCMOS25"), ("o", "LVDS_25")).unwrap();
        for (a, b) in [
            // LVCMOS inputs
            (("i", "LVCMOS18"), ("o", "LVCMOS33")),
            (("i", "LVCMOS33"), ("j", "LVCMOS25")),
            (("i", "PCI33_3"), ("j", "LVCMOS18")),
            // outputs, differential ones too
            (("o", "LVCMOS15"), ("o2", "LVCMOS12")),
            (("o", "LVDS_25"), ("o2", "LVCMOS33")),
            (("o", "SSTL135"), ("i", "LVCMOS15")),
            // two reference voltages
            (("i", "SSTL135"), ("j", "SSTL15")),
        ] {
            let e = hr(a, b).unwrap_err();
            assert!(e.contains("Bank 16 has one") && e.contains(a.1) && e.contains(b.1), "{e}");
        }
        assert!(hr(("i", "SUB_LVDS"), ("o", "LVCMOS33")).unwrap_err().contains("not a 7-series I/O standard"));

        // AD12 and AB8 are in bank 33 of the KC705 part, a high-performance bank.
        let hp = |a: &str, b: (&str, &str)| assign("XC7K325T", "FFG900", &["32", "33", "34"], &[("i", 1), (b.0, 1)], &(pin("i", "AD12", a) + &pin(b.0, "AB8", b.1)), false);
        for standard in ["LVDS", "DIFF_SSTL15", "SSTL12", "HSLVDCI_18", "SSTL15_DCI", "LVDCI_15"] {
            hp(standard, ("o", "LVCMOS15")).unwrap_or_else(|e| panic!("{standard}: {e}"));
        }
        for standard in ["HSTL_I_DCI_18", "SSTL135_DCI", "LVDCI_18", "HSUL_12_DCI"] {
            assert!(hp(standard, ("o", "LVCMOS15")).unwrap_err().contains("Bank 33 has one supply voltage"), "{standard}");
        }
        for standard in ["LVCMOS33", "LVCMOS25", "LVTTL", "LVDS_25", "TMDS_33", "BLVDS_25", "PCI33_3", "MOBILE_DDR", "SSTL15_R"] {
            assert!(hp(standard, ("j", "SSTL15")).unwrap_err().contains("not available in bank 33"), "{standard}");
        }
    }

    #[test]
    fn trial_ports_get_an_lvcmos_standard_that_fits_the_bank() {
        let build = |ports: &[(&str, usize)], xdc: &str| assign("XC7A35T", "CPG236", &[], ports, xdc, true);
        // A differential clock input says nothing about the supply: the others keep the 3.3 V default.
        let clock = pin("clk", "A16", "LVDS_25") + &pin("clk_n", "A17", "LVDS_25");
        let c = build(&[("clk", 1), ("clk_n", 1), ("d", 1), ("oq", 40)], &clock).unwrap();
        assert_eq!(c.pins.len(), 43);
        for (port, standard) in &c.io_types {
            assert_eq!(standard, if port.starts_with("clk") { "LVDS_25" } else { "LVCMOS33" }, "{port}");
        }
        // Next to an output the supply is known. Its own standard may lack a single-ended driver.
        let beside = |standard: &str| build(&[("o", 1), ("oq", 1), ("d", 1)], &(pin("o", "A16", standard)
            + "set_property PACKAGE_PIN A14 [get_ports oq]\nset_property PACKAGE_PIN A15 [get_ports d]\n"));
        for (standard, want) in [("LVDS_25", "LVCMOS25"), ("TMDS_33", "LVCMOS33"), ("SSTL15", "LVCMOS15"), ("HSUL_12", "LVCMOS12"), ("LVCMOS18", "LVCMOS18")] {
            let c = beside(standard).unwrap();
            assert_eq!((c.io_types["oq"].as_str(), c.io_types["d"].as_str()), (want, want), "beside {standard}");
        }
        assert!(beside("SSTL135").unwrap_err().contains("1.35 V"));
        // Free ports stay out of such a bank, and a port with a standard goes where it fits.
        let c = build(&[("o", 1), ("oq", 30)], &pin("o", "V17", "SSTL135")).unwrap();
        assert!(c.io_types.iter().all(|(port, s)| s == if port == "o" { "SSTL135" } else { "LVCMOS33" }));
        let c = build(&[("o", 1), ("ox", 1)], &(pin("o", "V17", "LVCMOS33") + "set_property IOSTANDARD LVCMOS18 [get_ports ox]\n")).unwrap();
        let bank = |port: &str| crate::core::artix_io_banks("XC7A35T", "CPG236").into_iter().find(|(_, pins)| pins.split(',').any(|p| p == c.pins[port])).unwrap().0;
        assert_ne!(bank("o"), bank("ox"));
    }

    #[test]
    fn hp_drive_strengths_follow_ug471() {
        let hp: HashSet<&str> = HashSet::from(["B1"]);
        let ports = CheckPorts { outputs: vec![("led".into(), 4)], ..Default::default() };
        for (standard, allowed) in [
            ("LVCMOS12", &["2", "4", "6", "8"][..]),
            ("LVCMOS15", &["2", "4", "6", "8", "12", "16"]),
            ("LVCMOS18", &["2", "4", "6", "8", "12", "16"]),
        ] {
            for ma in ["2", "4", "6", "8", "12", "16", "24"] {
                let c = parse(&format!(
                    "set_property -dict {{PACKAGE_PIN B1 IOSTANDARD {standard} DRIVE {ma}}} [get_ports {{led[0]}}]"
                ));
                assert!(c.notes.is_empty(), "{:?}", c.notes);
                assert_eq!(validate_io(&c, &ports, &hp).is_ok(), allowed.contains(&ma), "{standard} {ma}");
            }
        }
        // tests/nextpnr/check_artix7_io.py looks for this text
        let c = parse("set_property -dict {PACKAGE_PIN A1 IOSTANDARD LVCMOS33 DRIVE 24} [get_ports {led[0]}]");
        assert!(validate_io(&c, &ports, &hp).unwrap_err().starts_with("Unsupported DRIVE 24"));
    }
}
