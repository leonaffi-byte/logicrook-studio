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

fn decode(cell: &mut Value, next: &mut u64, inverters: &mut Vec<(u64, u64)>) -> Result<(), String> {
    let ty = cell["type"].as_str().unwrap_or("").to_owned();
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

pub(in crate::engine) fn prepare(raw: &[u8], dir: &Path) -> Result<String, String> {
    let mut data: Value = serde_json::from_slice(raw).map_err(|e| e.to_string())?;
    let top = &mut data["modules"]["top"];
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
    super::super::tie_unrouted_inputs(data, &dir.join("post_route.json"), false, true)
        .map(|(_, s)| s)
}

#[cfg(test)]
mod tests {
    use super::*;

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
