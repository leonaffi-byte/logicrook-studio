// SPDX-License-Identifier: MPL-2.0
//! Single-ended CST subset. Reject unsupported directives before routing.
use super::*;

fn statement(c: &mut ParsedConstraints, text: &str) -> Result<(), String> {
    let bad = || format!("Unsupported CST statement: {text}");
    let (op, rest) = text.split_once('"').ok_or_else(bad)?;
    let (port, value) = rest.split_once('"').ok_or_else(bad)?;
    if port.is_empty()
        || !port
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_$[]".contains(&b))
    {
        return Err(bad());
    }
    let value = value.trim();
    let (map, val) = match op.trim() {
        "IO_LOC" if !value.is_empty() && value.bytes().all(|b| b.is_ascii_alphanumeric()) => {
            (&mut c.pins, value.to_ascii_uppercase())
        }
        "IO_PORT" => {
            if value.is_empty() {
                return Err(bad());
            }
            let mut tail = value;
            while !tail.is_empty() {
                let (key, rest) = tail.split_once('=').ok_or_else(bad)?;
                let key = key.trim();
                let (val, rest) = rest
                    .trim_start()
                    .split_once(char::is_whitespace)
                    .unwrap_or((rest.trim(), ""));
                tail = rest.trim_start();
                if !matches!(
                    (key, val),
                    (
                        "IO_TYPE",
                        "LVCMOS33" | "LVCMOS25" | "LVCMOS18" | "LVCMOS15" | "LVCMOS12"
                    ) | ("PULL_MODE", "UP" | "DOWN" | "NONE")
                        | ("DRIVE", "4" | "8")
                        | ("SLEW_RATE", "SLOW" | "FAST")
                ) {
                    return Err(bad());
                }
                let old = if key == "IO_TYPE" {
                    c.io_types.insert(port.into(), val.into())
                } else {
                    c.cst_io
                        .entry(port.into())
                        .or_default()
                        .insert(key.into(), val.into())
                };
                if old.as_deref().is_some_and(|setting| setting != val) {
                    return Err(format!("Conflicting CST {key} settings for {port}"));
                }
            }
            return Ok(());
        }
        _ => return Err(bad()),
    };
    if map.get(port).is_some_and(|old| old != &val) {
        return Err(format!("Conflicting CST settings for {port}"));
    }
    map.insert(port.into(), val);
    Ok(())
}

pub fn parse(text: &str) -> ParsedConstraints {
    let mut c = ParsedConstraints::default();
    let mut buf = String::new();
    for line in text.lines() {
        let clean = line
            .split("//")
            .next()
            .unwrap_or("")
            .split('#')
            .next()
            .unwrap_or("");
        buf.push_str(clean);
        buf.push('\n');
    }
    for cmd in buf.split_inclusive(';') {
        let cmd = cmd.trim();
        if cmd.is_empty() {
            continue;
        }
        if let Some(s) = cmd.strip_suffix(';') {
            if let Err(e) = statement(&mut c, s.trim()) {
                c.notes.push(e)
            }
        } else {
            c.notes.push(format!("Missing semicolon in CST: {cmd}"))
        }
    }
    c
}

pub fn write(c: &ParsedConstraints) -> String {
    let mut out = String::new();
    for (net, pin) in &c.pins {
        out.push_str(&format!("IO_LOC \"{net}\" {pin};\n"));
    }
    for (net, std) in &c.io_types {
        out.push_str(&format!("IO_PORT \"{net}\" IO_TYPE={std};\n"));
    }
    for (net, values) in &c.cst_io {
        for (key, val) in values {
            out.push_str(&format!("IO_PORT \"{net}\" {key}={val};\n"));
        }
    }
    out
}

pub(in crate::engine) fn validate_io(
    model: &str,
    c: &ParsedConstraints,
    ports: &CheckPorts,
) -> Result<(), String> {
    for (net, options) in &c.cst_io {
        if model.starts_with("GW5") || c.io_types.get(net).map(String::as_str) != Some("LVCMOS33") {
            return Err(format!(
                "Additional CST properties for {net} require GW1 or GW2 LVCMOS33"
            ));
        }
        let base = net.split('[').next().unwrap_or(net);
        if (options.contains_key("DRIVE") || options.contains_key("SLEW_RATE"))
            && !ports.outputs.iter().any(|(name, _)| name == base)
        {
            return Err(format!(
                "CST DRIVE and SLEW_RATE require an output, got {net}"
            ));
        }
    }
    Ok(())
}

pub(in crate::engine) fn prepare(
    model: &str,
    package: &str,
    c: &mut ParsedConstraints,
    ports: &[(String, usize)],
    clk: &str,
    trial: bool,
) -> Result<(), String> {
    let mut pads = pins(model, package);
    let mut names = Vec::new();
    for (name, width) in ports {
        if *width == 1 {
            names.push(name.clone());
        } else {
            names.extend((0..*width).map(|b| format!("{name}[{b}]")));
        }
    }
    names.sort_by_key(|n| n != clk);
    let mut used = HashSet::new();
    let mut banks = BTreeMap::new();
    for net in c
        .pins
        .keys()
        .chain(c.io_types.keys())
        .chain(c.cst_io.keys())
    {
        if !names.contains(net) {
            return Err(format!("CST port {net} is absent from the design"));
        }
    }
    let mut assign = |name: &String, pad: &Pin, std: &String| -> Result<(), String> {
        if pad.reserved() {
            return Err(format!(
                "Pin {} is reserved for configuration on {model} {package}",
                pad.name
            ));
        }
        if !used.insert(pad.name) {
            return Err(format!("Duplicate pin {} for {name}", pad.name));
        }
        if banks
            .insert(pad.bank, std.clone())
            .is_some_and(|old| old != *std)
        {
            return Err(format!("Conflicting I/O voltages in bank {}", pad.bank));
        }
        Ok(())
    };
    for (name, number) in &c.pins {
        let pad = pads
            .iter()
            .find(|p| p.name == number)
            .ok_or_else(|| format!("Unknown pin {number} for {model} {package}"))?;
        let std = if trial {
            c.io_types
                .entry(name.clone())
                .or_insert_with(|| "LVCMOS33".into())
        } else {
            c.io_types
                .get(name)
                .ok_or_else(|| format!("Set IO_TYPE for {name} in the CST file"))?
        };
        assign(name, pad, std)?;
    }
    // Several labeled clock inputs fall back to fabric routing in the pinned
    // nextpnr databases. Prefer a dedicated route seen in the counter matrix.
    // Explicit board constraints always win, even on those packages.
    let preferred_clock = match (model, package) {
        ("GW1N-9C", "WLCSP81M") | ("GW1NR-9C", "LQFP144P") => "GCLKT_2",
        ("GW5A-25A", "LQFP100" | "LQFP144") => "GCLKT_10B",
        ("GW5A-25A", "MBGA121N") => "GCLKT_11B",
        ("GW5A-25A", _) => "GCLKT_6B",
        // K3 reaches global spines via a short local connection. The
        // default T input on this package routed the entire clock locally.
        ("GW5AT-60B", "UBGA225") => "GCLKC_18",
        ("GW5AT-60B", "UBGA324S" | "PBGA484A") => "GCLKT_19",
        ("GW5AST-138C", _) => "MGCLKT_6",
        _ => "",
    };
    for name in names {
        if c.pins.contains_key(&name) {
            continue;
        }
        if !trial {
            return Err(format!("Missing CST pin for {name}"));
        }
        let wants_clock = name == clk;
        pads.sort_by_key(|p| {
            (
                p.clock() != wants_clock,
                wants_clock
                    && !preferred_clock.is_empty()
                    && !p.functions.split(',').any(|f| f == preferred_clock),
                wants_clock && !p.functions.contains("GCLKT"),
                model.starts_with("GW5") && p.site.starts_with("IOL"),
                p.functions != "-",
            )
        });
        let pad = pads
            .iter()
            .find(|p| {
                !p.reserved()
                    && !used.contains(p.name)
                    && banks
                        .get(p.bank)
                        .zip(c.io_types.get(&name))
                        .is_none_or(|(a, b)| a == b)
            })
            .ok_or_else(|| format!("No unused, compatible {package} pin for {name}"))?;
        let std = c.io_types.entry(name.clone()).or_insert_with(|| {
            banks
                .get(pad.bank)
                .cloned()
                .unwrap_or_else(|| "LVCMOS33".into())
        });
        used.insert(pad.name);
        banks.insert(pad.bank, std.clone());
        c.pins.insert(name, pad.name.into());
    }
    if !parse(&write(c)).notes.is_empty() {
        return Err("Port or I/O type cannot be expressed in the supported CST subset.".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn clock_preference_only_applies_to_unassigned_trial_pins() {
        let mut c = ParsedConstraints::default();
        let ports = [("clk".to_string(), 1)];
        prepare("GW5A-25A", "PBGA256C", &mut c, &ports, "clk", true).unwrap();
        assert_eq!(c.pins["clk"], "L2");
        c.pins.insert("clk".into(), "B1".into());
        prepare("GW5A-25A", "PBGA256C", &mut c, &ports, "clk", true).unwrap();
        assert_eq!(c.pins["clk"], "B1");

        let mut c = ParsedConstraints::default();
        prepare("GW5AT-60B", "UBGA225", &mut c, &ports, "clk", true).unwrap();
        assert_eq!(c.pins["clk"], "K3");
        c.pins.insert("clk".into(), "F10".into());
        prepare("GW5AT-60B", "UBGA225", &mut c, &ports, "clk", true).unwrap();
        assert_eq!(c.pins["clk"], "F10");
    }

    #[test]
    fn cst_preserves_bus_bits_and_diagnoses_unsupported_properties() {
        let c = parse("IO_LOC \"led[1]\" 14; // demo\nIO_PORT \"led[1]\" IO_TYPE = LVCMOS33;");
        assert!(c.notes.is_empty());
        assert_eq!(parse(&write(&c)).pins["led[1]"], "14");
        for bad in [
            "IO_LOC \"x\" 2; IO_LOC \"x\" 3;",
            "IO_LOC \"x\" 2",
            "IO_PORT \"x\" IO_TYPE=LVCMOS33 DRIVE=32;",
            "IO_PORT \"x\" DRIVE=4; IO_PORT \"x\" DRIVE=8;",
            "IO_PORT \"x\" PULL_MODE = BAD;",
            "IO_PORT \"x\" SLEW_RATE=FAST!;",
            "IO_LOC \"x\" A1,B1;",
        ] {
            assert!(!parse(bad).notes.is_empty());
        }
    }
}
