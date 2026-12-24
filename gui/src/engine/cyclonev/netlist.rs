// SPDX-License-Identifier: MPL-2.0
//! Reconstruct only the logical netlist that Mistral actually routed.
//! The QSF and RBF checks are separate. Never look up disconnected input
//! values in synthesis JSON. They may have changed during packing.
use serde_json::{json, Value};
use std::path::Path;

fn binary(value: &Value, width: usize) -> bool {
    value
        .as_str()
        .is_some_and(|s| s.len() == width && s.bytes().all(|c| c == b'0' || c == b'1'))
}

// Return exact input and output signatures. Unsupported primitives or
// modes must stay unverified, even if a black box declaration exists.
fn signature(ty: &str, params: &Value) -> Option<(&'static str, &'static str)> {
    let params_count = params.as_object()?.len();
    let result = match ty {
        "MISTRAL_ALUT_ARITH"
            if params_count == 2 && binary(&params["LUT0"], 16) && binary(&params["LUT1"], 16) =>
        {
            ("A B C D0 D1 CI", "SO CO")
        }
        "MISTRAL_ALUT2" | "MISTRAL_ALUT3" | "MISTRAL_ALUT4" | "MISTRAL_ALUT5" | "MISTRAL_ALUT6" => {
            let n = (ty.as_bytes().last()? - b'0') as usize;
            if params_count != 1 || !binary(&params["LUT"], 1 << n) {
                return None;
            }
            (&"A B C D E F"[..2 * n - 1], "Q")
        }
        "MISTRAL_CONST"
            if params_count == 1
                && binary(&params["LUT"], 32)
                && params["LUT"].as_str()?.starts_with(&"0".repeat(31)) =>
        {
            ("", "Q")
        }
        _ if params_count != 0 => return None,
        "MISTRAL_FF" => ("CLK DATAIN ENA ACLR SCLR SDATA SLOAD", "Q"),
        "MISTRAL_NOT" | "MISTRAL_BUF" | "MISTRAL_CLKBUF" => ("A", "Q"),
        "MISTRAL_IB" => ("PAD", "O"),
        "MISTRAL_OB" => ("I", "PAD"),
        _ => return None,
    };
    Some(result)
}

// nextpnr writes vector connections, but one exported mux attribute per bit.
// RAM routing uses physical wires (including packer constants), never the
// single-bit soft-logic mux defaults.
fn memory(cell: &Value) -> Option<()> {
    let p = &cell["parameters"];
    let mlab = cell["type"] == "MISTRAL_MLAB";
    let (a, d) = if mlab {
        if !p.as_object()?.is_empty() {
            return None;
        }
        (5, 1)
    } else {
        if p.as_object()?.len() != 3 || !binary(&p["CFG_ABITS"], 32) || !binary(&p["CFG_DBITS"], 32)
        {
            return None;
        }
        let a = usize::from_str_radix(p["CFG_ABITS"].as_str()?, 2).ok()?;
        let d = usize::from_str_radix(p["CFG_DBITS"].as_str()?, 2).ok()?;
        if !matches!(
            (a, d),
            (8, 40) | (9, 20) | (10, 10) | (11, 5) | (12, 2) | (13, 1)
        ) {
            return None;
        }
        let init = p["INIT"].as_str()?;
        if (init.len() != d << a && init != "0".repeat(32))
            || !init.bytes().all(|b| matches!(b, b'0' | b'1' | b'x'))
        {
            return None;
        }
        (a, d)
    };
    let mut pins = vec![
        ("CLK1", 1),
        ("A1EN", 1),
        ("A1ADDR", a),
        ("B1ADDR", a),
        ("A1DATA", d),
        ("B1DATA", d),
    ];
    if !mlab {
        pins.push(("B1EN", 1));
    }
    if cell["connections"].as_object()?.len() != pins.len()
        || cell["port_directions"].as_object()?.len() != pins.len()
    {
        return None;
    }
    for (pin, width) in pins {
        let output = pin == "B1DATA";
        let bits = cell["connections"][pin].as_array()?;
        if bits.len() != width
            || cell["port_directions"][pin] != if output { "output" } else { "input" }
        {
            return None;
        }
        for (i, bit) in bits.iter().enumerate() {
            let key = if width == 1 {
                format!("FPGAFLOW_PIN_{pin}")
            } else {
                format!("FPGAFLOW_PIN_{pin}[{i}]")
            };
            if !bit.is_u64() || (!output && cell["attributes"][key] != "signal") {
                return None;
            }
        }
    }
    Some(())
}

fn decode(cell: &mut Value, next: &mut u64, inverters: &mut Vec<(u64, u64)>) -> Result<(), String> {
    let ty = cell["type"].as_str().unwrap_or("").to_owned();
    if ty == "MISTRAL_IO" {
        let pins = &cell["connections"];
        let dirs = &cell["port_directions"];
        let n = if pins.get("O").is_some() { 4 } else { 3 };
        if cell["parameters"] != json!({})
            || pins.as_object().map(|v| v.len()) != Some(n)
            || dirs.as_object().map(|v| v.len()) != Some(n)
        {
            return Err("Unsupported Mistral I/O mode".into());
        }
        for (key, dir) in [
            ("I", "input"),
            ("OE", "input"),
            ("PAD", "inout"),
            ("O", "output"),
        ]
        .iter()
        .take(n)
        {
            if dirs[*key] != *dir
                || pins[*key].as_array().map(Vec::len) != Some(1)
                || !pins[*key][0].is_u64()
                || (*dir == "input"
                    && cell["attributes"][format!("FPGAFLOW_PIN_{key}")] != "signal")
            {
                return Err(format!("Invalid MISTRAL_IO.{key}"));
            }
        }
        return Ok(());
    }
    if matches!(ty.as_str(), "MISTRAL_M10K" | "MISTRAL_MLAB") {
        return memory(cell)
            .ok_or_else(|| format!("Unsupported {ty} memory mode, initialization or wiring"));
    }
    let (inputs, outputs) = signature(&ty, &cell["parameters"])
        .ok_or_else(|| format!("No routed Cyclone V model for {ty} or its parameters"))?;
    let n = inputs.split_whitespace().count() + outputs.split_whitespace().count();
    if cell["connections"].as_object().map(|m| m.len()) != Some(n)
        || cell["port_directions"].as_object().map(|m| m.len()) != Some(n)
    {
        return Err(format!("Unexpected {ty} port count"));
    }
    for pin in outputs.split_whitespace() {
        let bits = &cell["connections"][pin];
        if cell["port_directions"][pin] != "output"
            || bits.as_array().map(Vec::len) != Some(1)
            || !bits[0].is_u64()
        {
            return Err(format!("Invalid {ty}.{pin} output"));
        }
    }
    for pin in inputs.split_whitespace() {
        if cell["port_directions"][pin] != "input" {
            return Err(format!("Invalid {ty}.{pin} direction"));
        }
        let mode=cell["attributes"][format!("FPGAFLOW_PIN_{pin}")].as_str()
            .ok_or("Missing Mistral pin states. Rebuild the optional router with scripts/build_mistral.py for routed checks.")?;
        let bits = cell["connections"][pin].as_array().ok_or("Missing input")?;
        let value = match (mode, bits.as_slice()) {
            ("one", []) => json!(["1"]),
            ("zero", []) => json!(["0"]),
            ("signal", [wire]) if wire.is_u64() => continue,
            ("signal", [])
                if ty == "MISTRAL_FF"
                    && pin == "SDATA"
                    && cell["attributes"]["FPGAFLOW_PIN_SLOAD"] == "zero" =>
            {
                json!(["0"])
            }
            ("inverted", [wire]) if wire.is_u64() => {
                *next = next.checked_add(1).ok_or("Net ID overflow")?;
                inverters.push((wire.as_u64().unwrap(), *next));
                json!([*next])
            }
            _ => return Err(format!("Inconsistent {ty}.{pin} wiring and mux state")),
        };
        cell["connections"][pin] = value;
    }
    // These two packer-only cells are respectively a through wire and
    // a constant. Express them as LUTs from the bundled ALM library.
    if ty == "MISTRAL_CONST" || ty == "MISTRAL_BUF" {
        let lut = if ty == "MISTRAL_BUF" {
            "1010"
        } else {
            cell["connections"]["A"] = json!(["0"]);
            cell["port_directions"]["A"] = json!("input");
            if cell["parameters"]["LUT"].as_str().unwrap().ends_with('1') {
                "1111"
            } else {
                "0000"
            }
        };
        cell["type"] = json!("MISTRAL_ALUT2");
        cell["parameters"]["LUT"] = json!(lut);
        cell["connections"]["B"] = json!(["0"]);
        cell["port_directions"]["B"] = json!("input");
    }
    Ok(())
}

// Yosys pads e.g. 8-bit RAMs to ten bits with X initialization. Allow
// padding only on lanes with no consumer, including module outputs.
fn check_padding(top: &Value) -> Option<()> {
    let cells = top["cells"].as_object()?;
    let mut unknown = std::collections::HashSet::new();
    for c in cells.values().filter(|c| c["type"] == "MISTRAL_M10K") {
        let q = c["connections"]["B1DATA"].as_array()?;
        if q.is_empty() {
            return None;
        }
        for (i, b) in c["parameters"]["INIT"].as_str()?.bytes().rev().enumerate() {
            if b == b'x' {
                unknown.insert(q[i % q.len()].as_u64()?);
            }
        }
    }
    if unknown.is_empty() {
        return Some(());
    }
    let used = |v: &Value| {
        v.as_array().is_some_and(|bits| {
            bits.iter()
                .filter_map(Value::as_u64)
                .any(|id| unknown.contains(&id))
        })
    };
    if top["ports"].as_object()?.values().any(|p| used(&p["bits"])) {
        return None;
    }
    for c in cells.values() {
        for (pin, wires) in c["connections"].as_object()? {
            if c["port_directions"][pin] != "output" && used(wires) {
                return None;
            }
        }
    }
    Some(())
}

pub(in crate::engine) fn prepare(raw: &[u8], dir: &Path) -> Result<String, String> {
    let mut data: Value = serde_json::from_slice(raw).map_err(|e| e.to_string())?;
    let top = &mut data["modules"]["top"];
    check_padding(top).ok_or("Unknown M10K initialization reaches a used data lane")?;
    let mut next = top["cells"]
        .as_object()
        .ok_or("Missing Cyclone V cells")?
        .values()
        .filter_map(|c| c["connections"].as_object())
        .flat_map(|ports| ports.values())
        .chain(
            ["netnames", "ports"]
                .iter()
                .filter_map(|key| top[*key].as_object())
                .flat_map(|items| items.values())
                .map(|net| &net["bits"]),
        )
        .filter_map(Value::as_array)
        .flatten()
        .filter_map(Value::as_u64)
        .max()
        .ok_or("Empty routed design")?;
    let mut inverters = Vec::new();
    let cells = top["cells"].as_object_mut().unwrap();
    for (name, cell) in cells.iter_mut() {
        decode(cell, &mut next, &mut inverters).map_err(|e| format!("{name}: {e}"))?;
    }
    for (a, q) in inverters {
        let cell = json!({"type":"MISTRAL_NOT","attributes":{},"parameters":{},"hide_name":1,
            "port_directions":{"A":"input","Q":"output"},"connections":{"A":[a],"Q":[q]}});
        if cells.insert(format!("$ff_mux_inv_{q}"), cell).is_some() {
            return Err("Inverter name collision".into());
        }
    }
    if cells
        .values()
        .any(|c| matches!(c["type"].as_str(), Some("MISTRAL_M10K" | "MISTRAL_MLAB")))
    {
        std::fs::write(dir.join("cyclonev_ram.v"), include_str!("ram.v"))
            .map_err(|e| e.to_string())?;
    }
    super::super::tie_unrouted_inputs(data, &dir.join("post_route.json"), false, true)
        .map(|(_, s)| s)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reject_memory_modes_mux_drift_and_missing_init() {
        let mut cell = json!({"type":"MISTRAL_M10K","parameters":{"CFG_ABITS":format!("{:032b}",10),
            "CFG_DBITS":format!("{:032b}",10),"INIT":"01".repeat(5120)},
            "connections":{},"port_directions":{},"attributes":{}});
        for (pin, n) in [
            ("A1ADDR", 10),
            ("B1ADDR", 10),
            ("A1DATA", 10),
            ("B1DATA", 10),
            ("A1EN", 1),
            ("B1EN", 1),
            ("CLK1", 1),
        ] {
            cell["connections"][pin] = json!((2..2 + n).collect::<Vec<_>>());
            cell["port_directions"][pin] = json!(if pin == "B1DATA" { "output" } else { "input" });
            for i in 0..n {
                let key = if n == 1 {
                    format!("FPGAFLOW_PIN_{pin}")
                } else {
                    format!("FPGAFLOW_PIN_{pin}[{i}]")
                };
                cell["attributes"][key] = json!("signal");
            }
        }
        assert!(memory(&cell).is_some());
        for (path, value) in [
            ("/parameters/INIT", json!("0")),
            ("/parameters/CFG_DBITS", json!(format!("{:032b}", 20))),
            ("/connections/B1ADDR", json!([2])),
            ("/attributes/FPGAFLOW_PIN_A1DATA[4]", json!("inverted")),
        ] {
            let mut bad = cell.clone();
            *bad.pointer_mut(path).unwrap() = value;
            assert!(memory(&bad).is_none());
        }
        cell["parameters"]["BAD_MODE"] = json!("1");
        assert!(memory(&cell).is_none());
    }

    fn ff() -> Value {
        json!({"type":"MISTRAL_FF","parameters":{},
            "attributes":{"FPGAFLOW_PIN_CLK":"signal","FPGAFLOW_PIN_ACLR":"one",
                "FPGAFLOW_PIN_ENA":"inverted","FPGAFLOW_PIN_SCLR":"zero",
                "FPGAFLOW_PIN_SLOAD":"zero","FPGAFLOW_PIN_SDATA":"signal","FPGAFLOW_PIN_DATAIN":"signal"},
            "port_directions":{"CLK":"input","ACLR":"input","ENA":"input","SCLR":"input","SLOAD":"input",
                "SDATA":"input","DATAIN":"input","Q":"output"},
            "connections":{"CLK":[2],"ACLR":[],"ENA":[3],"SCLR":[],"SLOAD":[],"SDATA":[],"DATAIN":[4],"Q":[5]}})
    }

    #[test]
    fn decode_packed_controls_without_the_synthesis_netlist() {
        let mut c = ff();
        let mut inv = vec![];
        let mut next = 5;
        decode(&mut c, &mut next, &mut inv).unwrap();
        assert_eq!(
            c["connections"],
            json!({"CLK":[2],"ACLR":["1"],"ENA":[6],"SCLR":["0"],"SLOAD":["0"],"SDATA":["0"],"DATAIN":[4],"Q":[5]})
        );
        assert_eq!(inv, vec![(3, 6)]);
        for (key, value) in [
            ("ACLR", "signal"),
            ("SLOAD", "one"),
            ("ENA", "zero"),
            ("CLK", "unknown"),
        ] {
            let mut cell = ff();
            cell["attributes"][format!("FPGAFLOW_PIN_{key}")] = json!(value);
            assert!(decode(&mut cell, &mut next, &mut inv).is_err(), "{key}");
        }
        let mut legacy = ff();
        legacy["attributes"] = json!({});
        assert!(decode(&mut legacy, &mut next, &mut inv)
            .unwrap_err()
            .contains("pin states"));
    }

    #[test]
    fn restore_mistral_through_wires_and_constant_values() {
        let mut next = 7;
        for bit in 0..=1 {
            let mut c = json!({"type":"MISTRAL_CONST","parameters":{"LUT":format!("{bit:032b}")},
                "port_directions":{"Q":"output"},"connections":{"Q":[5]}});
            decode(&mut c, &mut next, &mut vec![]).unwrap();
            assert_eq!(c["type"], "MISTRAL_ALUT2");
            assert_eq!(
                c["parameters"]["LUT"],
                if bit == 1 { "1111" } else { "0000" }
            );
        }
        let mut buf = json!({"type":"MISTRAL_BUF","parameters":{},"attributes":{"FPGAFLOW_PIN_A":"signal"},
            "port_directions":{"A":"input","Q":"output"},"connections":{"A":[2],"Q":[5]}});
        decode(&mut buf, &mut next, &mut vec![]).unwrap();
        assert_eq!(buf["connections"], json!({"A":[2],"B":["0"],"Q":[5]}));
        assert_eq!(buf["parameters"]["LUT"], "1010");
        assert!(signature("MISTRAL_ALUT4", &json!({"LUT":"0000"})).is_none());
        assert!(signature("MISTRAL_M10K", &json!({})).is_none());
    }
}
