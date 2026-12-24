// SPDX-License-Identifier: MPL-2.0
//! Confirm the package site and electrical properties reached the selected route.
//! Coordinates follow Apicula chipdb.rc2tbrl_0 on GW1 and GW2.
use super::*;

pub(in crate::engine) fn package_metrics(
    model: &str,
    package: &str,
    bytes: Vec<u8>,
) -> Result<Vec<u8>, String> {
    if (model, package) != ("GW1NS-4", "WLCSP49") {
        return Ok(bytes);
    }
    let mut report: Value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    // The routing graph has 56 IOBs but only 42 are bonded on this package.
    let count = pins(model, package).len();
    report["utilization"]["IOB"]["available"] = Value::from(count);
    serde_json::to_vec(&report).map_err(|e| e.to_string())
}

fn bel(die: &str, site: &str) -> Option<String> {
    let (last_x, last_y) = match die {
        "GW1N-1" | "GW1NZ-1" => (19, 10),
        "GW1N-4" | "GW1NS-4" => (37, 19),
        "GW1N-9" | "GW1N-9C" => (46, 28),
        "GW2A-18" | "GW2A-18C" => (55, 54),
        _ => return None,
    };
    let edge = site.as_bytes().get(2)?;
    let number = site
        .get(3..site.len() - 1)?
        .parse::<u32>()
        .ok()?
        .checked_sub(1)?;
    let (x, y) = match edge {
        b'T' => (number, 0),
        b'B' => (number, last_y),
        b'L' => (0, number),
        b'R' => (last_x, number),
        _ => return None,
    };
    Some(format!("X{x}Y{y}/IOB{}", site.chars().last()?))
}

pub(in crate::engine) fn check_pads(
    dev: &DeviceRow,
    part: &PartChoice,
    c: &ParsedConstraints,
    path: &Path,
) -> Result<(), String> {
    let legacy = legacy_graph(&dev.device, &part.part);
    if legacy.is_none() && c.cst_io.is_empty() {
        return Ok(());
    }
    let bytes = fs::read(path).map_err(|e| e.to_string())?;
    let route: Value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    let top = &route["modules"]["top"];
    let settings = &top["settings"];
    if settings["packer.partno"] != legacy.unwrap_or(&part.part)
        || settings["packer.chipdb"] != dev.die
        || settings
            .get("packer.speed")
            .is_some_and(|s| s != &part.speed)
    {
        return Err(format!("Unexpected Gowin router target for {}", part.part));
    }
    let mut by_bit = BTreeMap::new();
    for cell in top["cells"].as_object().ok_or("No routed cells")?.values() {
        let key = match cell["type"].as_str() {
            Some("IBUF") => "I",
            Some("OBUF" | "TBUF") => "O",
            Some("IOBUF") => "IO",
            _ => continue,
        };
        if let Some(bit) = cell["connections"][key][0].as_u64() {
            if by_bit.insert(bit, &cell["attributes"]).is_some() {
                return Err("Duplicate routed Gowin pad".into());
            }
        }
    }
    let pads = pins(&dev.device, &part.package);
    for (net, name) in &c.pins {
        if legacy.is_none() && !c.cst_io.contains_key(net) {
            continue;
        }
        let (port, idx) = match net.split_once('[') {
            Some((base, index)) => (
                base,
                index
                    .trim_end_matches(']')
                    .parse::<usize>()
                    .map_err(|_| "Invalid bit index")?,
            ),
            None => (net.as_str(), 0),
        };
        let attrs = top["ports"][port]["bits"][idx]
            .as_u64()
            .and_then(|id| by_bit.get(&id))
            .ok_or_else(|| format!("Missing routed I/O for {net}"))?;
        if legacy.is_some() {
            let expected = pads
                .iter()
                .find(|p| p.name == name)
                .and_then(|p| bel(&dev.die, p.site))
                .ok_or_else(|| format!("No site for {} pin {name}", part.package))?;
            if attrs["NEXTPNR_BEL"] != expected {
                return Err(format!(
                    "Expected {net} on {} pin {name} ({expected})",
                    part.package
                ));
            }
        }
        if let Some(options) = c.cst_io.get(net) {
            for (key, value) in options {
                let attr = format!("&{key}={value}");
                if attrs.get(&attr).is_none() && attrs[key] != *value {
                    return Err(format!("Router did not preserve {key}={value} on {net}"));
                }
            }
        }
    }
    Ok(())
}
