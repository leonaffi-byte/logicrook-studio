// SPDX-License-Identifier: MPL-2.0
//! Convert nextpnr's *routed* carry chain to the behavioral cells in
//! Yosys gowin/cells_sim.v. Keep the packer's input byte-for-byte intact.
use super::*;
use serde_json::json;

fn connected(c: &Value, port: &str) -> bool {
    c["connections"][port]
        .as_array()
        .is_some_and(|a| !a.is_empty())
}

fn input(c: &mut Value, port: &str, bit: &str) {
    c["port_directions"][port] = json!("input");
    c["connections"][port] = json!([bit]);
}

fn remove_port(c: &mut Value, port: &str) {
    for key in ["port_directions", "connections"] {
        if let Some(map) = c[key].as_object_mut() {
            map.remove(port);
        }
    }
}

fn alu(c: &mut Value) -> Result<(), String> {
    let param = &c["parameters"];
    let mode = param["ALU_MODE"].as_str().unwrap_or("");
    let raw = param
        .get("RAW_ALU_LUT")
        .map(|v| {
            u32::from_str_radix(v.as_str().unwrap_or(""), 2)
                .map_err(|_| "Malformed Gowin ALU table")
        })
        .transpose()?;
    let source = param["CIN_NETTYPE"].as_str().unwrap_or("").to_owned();
    // Carry endpoints have dedicated, non-arithmetic modes. Model the
    // identity link or constant source with the existing buffer primitives.
    if matches!(mode, "C2L" | "ONE2C") || (source == "LOGIC" && raw == Some(10)) {
        let tail = connected(c, "SUM");
        let output = if tail { "SUM" } else { "COUT" };
        let from = if tail { "CIN" } else { "I0" };
        let bit = if connected(c, from) {
            c["connections"][from].clone()
        } else if tail || source == "LOGIC" {
            return Err("Unconnected carry adapter".into());
        } else if mode == "ONE2C" {
            json!(["1"])
        } else {
            json!(["0"])
        };
        let dest = c["connections"][output].clone();
        c["type"] = json!("LUT1");
        c["parameters"] = json!({"INIT":"10"});
        c["connections"] = json!({"I0":bit,"F":dest});
        c["port_directions"] = json!({"I0":"input","F":"output"});
        return Ok(());
    }
    let number = u32::from_str_radix(mode, 2).map_err(|_| "Unknown Gowin ALU mode")?;
    if number > 9 {
        return Err("Unsupported Gowin ALU mode".into());
    }
    // nextpnr 43d068fb pack_luts.cc folds constant ADDSUB operands into
    // the physical LUT. Reconstruct the equivalent logical inputs.
    if let Some(table) = raw {
        let (pin, constant, add) = match (number, table) {
            (2, 0x303f) => ("I0", "1", "1"),
            (2, 0xc0cf) => ("I0", "1", "0"),
            (2, 0xc0c0) => ("I0", "0", "1"),
            (2, 0x3030) => ("I0", "0", "0"),
            (2, 0x505a) => ("I1", "1", "1"),
            (2, 0xa0aa) => ("I1", "0", "1"),
            _ => return Err(format!("Unrecognized Gowin carry table {table:#x}")),
        };
        if connected(c, pin) || connected(c, "I3") {
            return Err("Unexpected folded ALU wiring".into());
        }
        input(c, pin, constant);
        input(c, "I3", add);
    }
    if !connected(c, "CIN") {
        let bit = match source.as_str() {
            "VCC" => "1",
            "GND" => "0",
            _ => return Err("Missing carry input".into()),
        };
        input(c, "CIN", bit);
    }
    remove_port(c, "I2");
    c["parameters"] = json!({"ALU_MODE":format!("{number:032b}")});
    Ok(())
}

fn translate(mut v: Value, dir: &Path) -> Result<String, String> {
    let module = &mut v["modules"]["top"];
    dsp::products(module, true)?;
    // A generated carry adapter and its output can have identical
    // names. Yosys imports both into a single namespace.
    let names: HashSet<_> = module["cells"]
        .as_object()
        .ok_or("No routed Gowin top module")?
        .keys()
        .cloned()
        .collect();
    if let Some(nets) = module["netnames"].as_object_mut() {
        nets.retain(|key, _| !names.contains(key));
    }
    let cells = module["cells"].as_object_mut().unwrap();
    let supply = cells
        .values()
        .find(|c| c["type"] == "GOWIN_VCC" && connected(c, "V"))
        .map(|c| c["connections"]["V"].clone());
    if cells
        .values()
        .any(|c| c["type"] == "GSR" && supply.as_ref() != Some(&c["connections"]["GSRI"]))
    {
        return Err(
            "The routed design uses an active global reset. No verification model is available."
                .into(),
        );
    }
    cells.retain(|_, c| {
        // PINCFG controls configuration options only. Empty C2L slots are
        // physical carry chain padding with no logical inputs or outputs.
        // Only the constant-enabled, output-free GW1NZ bias block is inert.
        !(c["type"] == "BANDGAP"
            && supply.as_ref() == Some(&c["connections"]["BGEN"])
            && c["connections"].as_object().is_some_and(|p| p.len() == 1))
            && c["type"] != "GSR"
            && !(c["type"] == "PINCFG"
                && c["port_directions"]
                    .as_object()
                    .is_some_and(|p| p.values().all(|d| d == "input")))
            && !(c["type"] == "ALU"
                && c["parameters"]["ALU_MODE"] == "C2L"
                && !connected(c, "SUM")
                && !connected(c, "COUT"))
    });
    for c in cells.values_mut() {
        let ty = c["type"].as_str().unwrap_or("").to_owned();
        match ty.as_str() {
            "GOWIN_VCC" => c["type"] = json!("VCC"),
            "GOWIN_GND" => c["type"] = json!("GND"),
            "IBUF" | "OBUF" | "IOBUF" | "TBUF" => {
                if let Some(params) = c["parameters"].as_object_mut() {
                    params.retain(|k, _| !k.starts_with("NET_"));
                }
            }
            "ALU" => alu(c)?,
            "LUT1" | "LUT2" | "LUT3" | "LUT4" => {
                for n in 0..usize::from(ty.as_bytes()[3] - b'0') {
                    let port = format!("I{n}");
                    if !connected(c, &port) {
                        input(c, &port, "0")
                    }
                }
            }
            _ => {}
        }
    }
    if bsram::normalize(module, true)? {
        fs::write(dir.join("gowin_sp9.v"), include_str!("sp9.v")).map_err(|e| e.to_string())?;
    }
    if v["modules"]["top"]["cells"].as_object().is_some_and(|c| c.values().any(|c| c["type"] == "IOBUF")) {
        fs::write(dir.join("gowin_iobuf.v"), IOBUF).map_err(|e| e.to_string())?;
    }
    tie_unrouted_inputs(v, &dir.join("post_route.json"), false, true).map(|(_, t)| t)
}

/// The bundled Yosys model drives `I` from the pad and leaves the output `O` open.
const IOBUF: &str = "module IOBUF(output O, inout IO, input I, OEN);\n  assign IO = OEN ? 1'bz : I;\n  assign O = IO;\nendmodule\n";

pub(in crate::engine) fn reference(mut v: Value, top: &str, dir: &Path) -> Result<(), String> {
    dsp::products(&mut v["modules"][top], false)?;
    bsram::normalize(&mut v["modules"][top], false)?;
    tie_unrouted_inputs(v, &dir.join("synth_formal.json"), false, false).map(|_| ())
}

// A data input on a global-capable pad can also trigger nextpnr's
// dedicated routing warning. Identify actual clocks by the connected
// input ports, not by a net's spelling or the pad's capability.
fn routing_notes(netlist: &Value, log: &str, notes: &mut Vec<String>) {
    let top = &netlist["modules"]["top"];
    let Some(nets) = top["netnames"].as_object() else {
        return;
    };
    let mut clock_bits = std::collections::HashSet::new();
    for cell in top["cells"]
        .as_object()
        .into_iter()
        .flat_map(|c| c.values())
    {
        let Some(ports) = cell["connections"].as_object() else {
            continue;
        };
        for (port, bits) in ports {
            if matches!(
                port.as_str(),
                "CLK" | "CLKA" | "CLKB" | "PCLK" | "FCLK" | "CLKIN" | "WCLK" | "RCLK"
            ) && cell["port_directions"][port] == "input"
            {
                clock_bits.extend(
                    bits.as_array()
                        .into_iter()
                        .flatten()
                        .filter_map(Value::as_u64),
                );
            }
        }
    }
    let clock = |net: &Value| {
        net["bits"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_u64)
            .any(|bit| clock_bits.contains(&bit))
    };
    let mut fallback = false;
    let mut other = None;
    for line in log.lines() {
        let Some((name, detail)) = line
            .split_once("Failed to route net '")
            .and_then(|(_, rest)| rest.split_once("' from "))
        else {
            continue;
        };
        if !detail.contains("using dedicated routing.") {
            continue;
        }
        if nets
            .get(name)
            .is_some_and(|net| clock(net) && !uses_spine(net))
        {
            fallback = true;
        } else {
            other.get_or_insert(name);
        }
    }
    if fallback {
        notes.push("Gowin clock routing fell back to fabric wiring. Review the pin choice and routing warnings in best.log.".into());
    }
    if let Some(name) = other {
        notes.push(format!("Gowin could not use dedicated routing for net '{name}'. Review the affected connections in best.log."));
    }
    if nets
        .values()
        .any(|net| clock(net) && uses_spine(net) && uses_local_wire(net))
    {
        notes.push("A Gowin clock net uses both a global spine and local fabric wires. Check the clock path in post_pnr.json and validate timing on the board.".into());
    }
}

// nextpnr stores semicolon-separated wire, pip, strength triples.
fn route_wires(net: &Value) -> impl Iterator<Item = &str> {
    net["attributes"]["ROUTING"]
        .as_str()
        .unwrap_or_default()
        .split(';')
        .step_by(3)
        .filter_map(|wire| wire.split_once('/').map(|(_, name)| name))
}

fn uses_spine(net: &Value) -> bool {
    route_wires(net).any(|name| name.starts_with("SPINE"))
}

fn uses_local_wire(net: &Value) -> bool {
    route_wires(net).any(|name| {
        matches!(
            name.as_bytes(),
            [
                b'N' | b'S' | b'E' | b'W',
                b'0'..=b'9',
                b'0'..=b'9',
                b'0'..=b'9'
            ] | [b'X', b'0'..=b'9', b'0'..=b'9']
        )
    })
}

pub(in crate::engine) fn prepare_netlist(
    src: &Path,
    dir: &Path,
    notes: &mut Vec<String>,
    log: &str,
) -> std::io::Result<Result<String, String>> {
    let data = fs::read(src)?;
    fs::write(dir.join("post_pnr.json"), &data)?;
    Ok(serde_json::from_slice(&data)
        .map_err(|e| e.to_string())
        .and_then(|v| {
            routing_notes(&v, log, notes);
            translate(v, dir)
        }))
}

#[cfg(test)]
#[test]
fn dedicated_warnings_only_identify_clock_inputs_on_the_affected_net() {
    let inspect = |a: &str, b: &str, signal: &str| {
        let netlist = json!({"modules":{"top":{
            "cells":{"reg":{"connections":{"CLK":[11], "D":[12]}, "port_directions":{"CLK":"input","D":"input"}}},
            "netnames":{
                "enable":{"bits":[11], "attributes":{"ROUTING":a}},
                "clk_data[2]":{"bits":[12], "attributes":{"ROUTING":b}}
            }
        }}});
        let log = format!("Warning: Failed to route net '{signal}' from X1Y4/F6 to X3Y4/C1 using dedicated routing.");
        let mut notes = Vec::new();
        routing_notes(&netlist, &log, &mut notes);
        notes.join("\n")
    };
    let spine = "X75Y47/SPINE24;X110Y55/SPINE24/PCLK0;5";
    let local = "X0Y45/N100;X0Y45/N100/Q6;5";
    let mixed = format!("{local};{spine}");
    let data = inspect(spine, &mixed, "clk_data[2]");
    assert!(data.contains("net 'clk_data[2]'"));
    assert!(!data.contains("clock"));
    assert!(inspect(local, spine, "enable").contains("clock routing fell back"));
    assert!(inspect(&mixed, local, "clk_data[2]").contains("both a global spine"));
    assert!(!inspect(local, spine, "unknown").contains("clock"));
    assert!(
        inspect(&format!("{spine};X0Y42/X01;X0Y42/X01/S262;5"), "", "enable")
            .contains("both a global spine")
    );
}
