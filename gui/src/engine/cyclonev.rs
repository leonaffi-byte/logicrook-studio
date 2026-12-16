// SPDX-License-Identifier: MPL-2.0
//! Mistral preview. Explicit assignments for the tested FPGA-side board I/O.
pub(super) mod netlist;
use super::{find_exe, CheckPorts, ParsedConstraints};
use crate::workspace::{BoardPreset, BOARD_PRESETS};
use std::{collections::BTreeSet, path::PathBuf};

pub fn router() -> Result<PathBuf, String> {
    let root = std::env::var_os("FPGAFLOW_MISTRAL").map(PathBuf::from);
    let pnr = root.and_then(|p| {
        find_exe(&p.join("bin"), &["nextpnr-mistral"])
            .or_else(|| find_exe(&p, &["nextpnr-mistral"]))
    });
    pnr.ok_or_else(||"Set FPGAFLOW_MISTRAL to the installation containing nextpnr-mistral. See results/cyclonev/README.md.".into())
}

pub fn parse(text: &str) -> ParsedConstraints {
    let mut c = ParsedConstraints::default();
    let mut placed = BTreeSet::new();
    for (i, line) in text.lines().enumerate() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if let ["set_location_assignment", pin, "-to", name] =
            line.split_ascii_whitespace().collect::<Vec<_>>().as_slice()
        {
            if let Some(site) = pin.strip_prefix("PIN_") {
                if !site.is_empty()
                    && site
                        .bytes()
                        .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit())
                    && name
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"_[]".contains(&b))
                    && !c.pins.contains_key(*name)
                    && placed.insert(site)
                {
                    c.pins.insert(name.to_string(), site.to_string());
                    continue;
                }
            }
        }
        c.notes.push(format!(
            "QSF line {} has an unsupported or duplicate pin assignment.",
            i + 1
        ));
    }
    c
}

pub fn write(c: &ParsedConstraints) -> String {
    c.pins
        .iter()
        .map(|(port, site)| format!("set_location_assignment PIN_{site} -to {port}\n"))
        .collect()
}

fn profile(device: &str) -> Result<&'static BoardPreset, String> {
    BOARD_PRESETS
        .iter()
        .find(|b| b.flow == "cyclonev" && b.device == device)
        .ok_or_else(|| format!("No tested board profile for {device}."))
}

pub(super) fn validate(
    device: &str,
    c: &ParsedConstraints,
    ports: &CheckPorts,
) -> Result<(), String> {
    let b = profile(device)?;
    let mut count = 0;
    for (input, signals) in [(true, &ports.inputs), (false, &ports.outputs)] {
        for (name, width) in signals {
            for bit in 0..*width {
                let key = if *width == 1 {
                    name.clone()
                } else {
                    format!("{name}[{bit}]")
                };
                let site = c
                    .pins
                    .get(&key)
                    .ok_or_else(|| format!("Missing QSF assignment for {key}."))?;
                if (input && site != b.clk_pin) || (!input && !b.leds.split(',').any(|s| s == site))
                {
                    return Err(format!("The {} preview accepts only its clock input and LED outputs. Check {key} on PIN_{site}.",b.name));
                }
                count += 1;
            }
        }
    }
    if !ports.inouts.is_empty() || count != c.pins.len() || !c.pins.values().any(|s| s == b.clk_pin)
    {
        return Err(format!(
            "Assign the {} clock and every LED output exactly once.",
            b.name
        ));
    }
    Ok(())
}

/// Verify that each top-level bit reaches an actual placed IO cell bearing
/// its requested location. A QSF directive alone is not proof of placement.
pub fn check_pads(bytes: &[u8], c: &ParsedConstraints) -> Result<(), String> {
    let json: serde_json::Value = serde_json::from_slice(bytes).map_err(|e| e.to_string())?;
    let top = json["modules"]
        .as_object()
        .and_then(|m| m.values().next())
        .ok_or("Missing routed top")?;
    let cells = top["cells"].as_object().ok_or("Missing routed cells")?;
    let mut seen = BTreeSet::new();
    for (name, port) in top["ports"].as_object().ok_or("Missing routed ports")? {
        let bits = port["bits"].as_array().ok_or("Missing pin vector")?;
        for (index, bit) in bits.iter().enumerate() {
            let key = if bits.len() == 1 {
                name.clone()
            } else {
                format!("{name}[{index}]")
            };
            let pin = c
                .pins
                .get(&key)
                .ok_or_else(|| format!("Unexpected routed port {key}"))?;
            let kind = if port["direction"] == "input" {
                "MISTRAL_IB"
            } else {
                "MISTRAL_OB"
            };
            let expected = format!("PIN_{pin}");
            let count = cells
                .values()
                .filter(|cell| {
                    cell["type"] == kind
                        && cell["connections"]["PAD"][0] == *bit
                        && cell["attributes"]["LOC"] == expected
                        && cell["attributes"]["NEXTPNR_BEL"]
                            .as_str()
                            .is_some_and(|s| s.starts_with("MISTRAL_IO."))
                })
                .count();
            if count != 1 || !seen.insert(key.clone()) {
                return Err(format!("Could not verify {key} placement at {expected}."));
            }
        }
    }
    if seen.len() != c.pins.len() {
        return Err("Routed pin count differs from QSF.".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reject_pin_drift_and_extra_directives() {
        let text = "set_location_assignment PIN_V11 -to clk\n";
        let c = parse(text);
        assert_eq!(write(&c), text);
        assert!(!parse(&text.repeat(2)).notes.is_empty());
        assert!(!parse("set_global_assignment -name DEVICE unknown")
            .notes
            .is_empty());
        let data = serde_json::json!({"modules":{"top":{"ports":{"clk":{"direction":"input","bits":[1]}},"cells":{"pin":{
            "type":"MISTRAL_IB","connections":{"PAD":[1]},"attributes":{"LOC":"PIN_V11","NEXTPNR_BEL":"MISTRAL_IO.1"}}}}}});
        let data = data.to_string();
        check_pads(data.as_bytes(), &c).unwrap();
        assert!(check_pads(data.replace("V11", "U11").as_bytes(), &c).is_err());
    }
}
