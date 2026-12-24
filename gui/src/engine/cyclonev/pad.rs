// SPDX-License-Identifier: MPL-2.0
//! Checks shared by GateMate and Mistral tri-state and bidirectional pads.
use super::super::{CheckPorts, PortList};
use serde_json::{json, Value};
use std::path::Path;

pub(in crate::engine) fn remap(
    path: &Path,
    script: &str,
    cv: bool,
) -> Option<(String, &'static str)> {
    // Keep the original synthesis order on designs without these cells.
    let bytes = std::fs::read(path).ok()?;
    let text = std::str::from_utf8(&bytes).ok()?;
    if cv && text.contains(r#""$_TBUF_""#) {
        let script=script.replace("synth_intel_alm -family cyclonev","synth_intel_alm -family cyclonev -noiopad")
            .replace(super::super::WRITE_SYNTH_NETLIST,&format!("iopadmap -bits -outpad MISTRAL_OB I:PAD -inpad MISTRAL_IB O:PAD -toutpad MISTRAL_IO OE:I:PAD -tinoutpad MISTRAL_IO OE:O:I:PAD A:top; {}",super::super::WRITE_SYNTH_NETLIST));
        Some((
            script,
            "Mapping tri-state enables and feedback to MISTRAL_IO after technology mapping.",
        ))
    } else if !cv && text.contains(r#""type": "CC_MULT""#) {
        Some((script.replace("synth_gatemate -luttree","synth_gatemate -luttree -nomult"),
            "Mapping GateMate multiplication to LUTs and carry chains for routed verification (-nomult)."))
    } else {
        None
    }
}

pub(in crate::engine) fn observe(ports: &mut CheckPorts, all: &PortList) -> Result<(), String> {
    for name in &ports.inouts {
        let entry = all
            .iter()
            .find(|(n, _)| n == name)
            .ok_or("Missing bidirectional port")?;
        ports.outputs.push(entry.clone());
    }
    Ok(())
}

pub(in crate::engine) fn needed(post: &str) -> bool {
    ["MISTRAL_IO", "CC_TOBUF", "CC_IOBUF"]
        .iter()
        .any(|ty| post.contains(&format!(r#""type":"{ty}""#)))
}

// An external weak driver holds every bidirectional pin at a random level. A strong output overrides it, so a pad
// that drives when it should float shows its own level. The pin never floats, because logic would then read 'z' in
// the RTL and a level in the routed netlist. Both sides get the same levels on two separate nets.
pub(in crate::engine) fn drivers(ports: &CheckPorts) -> String {
    let mut drive = String::new();
    if !ports.inouts.is_empty() {
        drive += "  integer __pad_seed = 2;\n";
    }
    for name in &ports.inouts {
        let width = width(ports, name);
        drive += &format!("  reg [{}:0] __pad_{name} = 0;\n", width - 1);
        for side in ["rtl", "gate"] {
            drive += &format!("  assign (weak0, weak1) __{side}_{name} = __pad_{name};\n");
        }
    }
    drive
}

/// New external levels for the next cycle. They use their own seed, so the other inputs stay as they were.
pub(in crate::engine) fn stimulus(ports: &CheckPorts) -> String {
    ports.inouts.iter().map(|name| {
        let words = vec!["$random(__pad_seed)"; width(ports, name).div_ceil(32)].join(", ");
        format!("      __pad_{name} = {{{words}}};\n")
    }).collect()
}

fn width(ports: &CheckPorts, name: &str) -> usize {
    ports.outputs.iter().find(|(n, _)| n == name).map_or(1, |(_, w)| (*w).max(1))
}

// Split four-state package pins into ordinary Boolean obligations.
// Prove both data and enable independently, even during high impedance.
// The read signal is a common free input, including while driving.
pub(super) fn split(top: &mut Value) -> Option<Vec<(String, usize, String)>> {
    let mut pads = std::collections::BTreeMap::new();
    for (name, c) in top["cells"].as_object()? {
        let (pad, data, en, read) = match c["type"].as_str()? {
            "CC_TOBUF" => ("O", "A", "T", "Y"),
            "CC_IOBUF" => ("IO", "A", "T", "Y"),
            "MISTRAL_IO" => ("PAD", "I", "OE", "O"),
            _ => continue,
        };
        let w = &c["connections"];
        if c["parameters"] != json!({})
            || pads
                .insert(w[pad][0].as_u64()?, (name.clone(), data, en, read))
                .is_some()
        {
            return None;
        }
    }
    let mut result = vec![];
    let ports = top["ports"].as_object()?.clone();
    for (port, desc) in ports {
        let input = desc["direction"] == "inout";
        for (i, b) in desc["bits"].as_array()?.iter().enumerate() {
            let Some((name, data, en, read)) = pads.remove(&b.as_u64()?) else {
                if input {
                    return None;
                }
                continue;
            };
            let cell = top["cells"].as_object_mut()?.remove(&name)?;
            let w = &cell["connections"];
            if !input && desc["direction"] != "output" {
                return None;
            }
            if w.as_object()?.len() != if input { 4 } else { 3 } {
                return None;
            }
            result.push((port.clone(), i, cell["type"].as_str()?.into()));
            for pin in [data, en] {
                let key = format!("lr_pad_{}_{}", result.len(), pin);
                if top["netnames"].get(&key).is_some()
                    || top["ports"].get(&key).is_some()
                    || w[pin].as_array()?.len() != 1
                {
                    return None;
                }
                top["ports"][key] = json!({"direction":"output","bits":w[pin]});
            }
            if input {
                if !w[read][0].is_u64() {
                    return None;
                }
                top["ports"][&port]["direction"] = json!("input");
                top["ports"][&port]["bits"][i] = w[read][0].clone();
            } else {
                top["ports"][&port]["bits"][i] = w[data][0].clone();
            }
        }
    }
    pads.is_empty().then_some(result)
}
