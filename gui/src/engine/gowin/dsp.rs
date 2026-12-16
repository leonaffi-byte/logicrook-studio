// SPDX-License-Identifier: MPL-2.0
//! Decode each side of a Gowin product independently. The proof uses the
//! actual routed pins, including clock and reset for registered outputs.
use serde_json::{json, Map, Value};

mod registers;
pub(in crate::engine) use registers::{map_outputs, OutputMode};

fn constants(cells: &Map<String, Value>) -> impl Fn(&Value) -> Option<bool> + Copy {
    let supply = |name: &str, pin: &str| {
        cells.values().find_map(|c| {
            let ty = c["type"].as_str()?;
            let [v] = c["connections"][pin].as_array()?.as_slice() else {
                return None;
            };
            (ty.strip_prefix("GOWIN_").unwrap_or(ty) == name)
                .then(|| v.as_u64())
                .flatten()
        })
    };
    let low = supply("GND", "G");
    let high = supply("VCC", "V");
    move |bit: &Value| match bit.as_str() {
        Some("0") => Some(false),
        Some("1") => Some(true),
        _ => {
            let id = bit.as_u64()?;
            match (Some(id) == low, Some(id) == high) {
                (true, false) => Some(false),
                (false, true) => Some(true),
                _ => None,
            }
        }
    }
}

fn width(cell: &Value) -> Option<usize> {
    match cell["type"].as_str()? {
        "MULT9X9" => Some(9),
        "MULT18X18" => Some(18),
        "MULTALU27X18" => Some(27),
        _ => None,
    }
}

// Only time the standalone products whose controls the verifier can decode.
pub(in crate::engine) fn profile(module: &Value, die: &str) -> Option<(usize, bool)> {
    let cells = module["cells"].as_object()?;
    let mut products = cells
        .values()
        .filter_map(|c| Some((c, width(c)?)))
        .peekable();
    products.peek()?;
    let constant = constants(cells);
    let mut supported = true;
    let mut count = 0;
    for (c, w) in products {
        count += 1;
        supported &= (w == 27) == (die == "GW5A-25A") && unpack(c, w, false, constant).is_some();
    }
    Some((count, supported))
}

pub(super) fn products(module: &mut Value, routed: bool) -> Result<(), String> {
    if routed {
        registers::expand(module)?;
    }
    let cells = module["cells"]
        .as_object_mut()
        .ok_or("Missing Gowin cells")?;
    let constant = constants(cells);
    for (name, cell) in cells {
        let Some(width) = width(cell) else { continue };
        let Some(value) = unpack(cell, width, routed, constant) else {
            return Err(format!(
                "Unsupported Gowin multiplier configuration or wiring on {name}"
            ));
        };
        *cell = value;
    }
    Ok(())
}

fn unpack(
    c: &Value,
    width: usize,
    routed: bool,
    constant: impl Fn(&Value) -> Option<bool>,
) -> Option<Value> {
    let gw5 = width == 27;
    if gw5 {
        // Only accept the unregistered signed product emitted by mult27.v.
        // Cascades and the two halves of MULT27X36 have other semantics.
        let attrs = &c["attributes"];
        if c["parameters"] != json!({"C_SEL":"0"})
            || ["MULT27X36_MAIN", "MULT27X36_AUX", "USE_CASCADE_OUT"]
                .iter()
                .any(|key| attrs.get(*key).is_some())
        {
            return None;
        }
    } else if !c["parameters"].as_object()?.is_empty() {
        return None;
    }
    let mut pins = c["connections"].as_object()?.clone();
    let mut control = |key: &str| {
        let data = pins.remove(key)?;
        let [bit] = data.as_array()?.as_slice() else {
            return None;
        };
        if c["port_directions"][key] != "input" {
            return None;
        }
        constant(bit)
    };
    let (bw, yw, signed) = if gw5 {
        for pin in ["ACCSEL", "PSEL", "ASEL", "PADDSUB", "CSEL", "CASISEL"] {
            if control(pin)? {
                return None;
            }
        }
        (18, 48, true)
    } else {
        for pin in ["CLK", "CE", "RESET", "ASEL", "BSEL"] {
            if control(pin)? {
                return None;
            }
        }
        let signed = control("ASIGN")?;
        if control("BSIGN")? != signed {
            return None;
        }
        (width, width * 2, signed)
    };
    let mut bus = |key: &str, n: usize, direction: &str| {
        let mut bits = Vec::with_capacity(n);
        if routed {
            for i in 0..n {
                let pin = format!("{key}{i}");
                if c["port_directions"][&pin] != direction {
                    return None;
                }
                let data = pins.remove(&pin)?;
                let [bit] = data.as_array()?.as_slice() else {
                    return None;
                };
                bits.push(bit.clone());
            }
        } else {
            if c["port_directions"][key] != direction {
                return None;
            }
            bits = pins.remove(key)?.as_array()?.clone();
        }
        if bits.len() != n
            || bits
                .iter()
                .any(|b| b.as_u64().is_none() && (direction == "output" || constant(b).is_none()))
        {
            return None;
        }
        Some(bits)
    };
    let a = bus("A", width, "input")?;
    let b = bus("B", bw, "input")?;
    let y = bus("DOUT", yw, "output")?;
    if gw5 {
        for (key, n) in [
            ("C", 48),
            ("D", 26),
            ("CLK", 2),
            ("CE", 2),
            ("RESET", 2),
            ("ADDSUB", 2),
            ("CASI", 48),
            ("SIA", 27),
        ] {
            // nextpnr disconnects unused dedicated cascade wires on heads.
            // The loop below rejects any that are still connected.
            if routed && matches!(key, "CASI" | "SIA") {
                continue;
            }
            if bus(key, n, "input")?
                .iter()
                .any(|v| constant(v) != Some(false))
            {
                return None;
            }
        }
    }
    for (pin, data) in pins {
        let bits = data.as_array()?;
        if bits.is_empty() {
            continue;
        }
        if gw5
            || !matches!(pin.as_str(), "SIA" | "SIB")
            || routed
            || c["port_directions"][&pin] != "input"
            || bits.len() != width
            || bits.iter().any(|v| constant(v) != Some(false))
        {
            return None;
        }
    }
    Some(json!({
        "hide_name":c["hide_name"],"type":"$mul","attributes":{},
        "parameters":{"A_WIDTH":width,"B_WIDTH":bw,"Y_WIDTH":yw,"A_SIGNED":u8::from(signed),"B_SIGNED":u8::from(signed)},
        "connections":{"A":a,"B":b,"Y":y},
        "port_directions":{"A":"input","B":"input","Y":"output"}
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    pub(super) fn gw5a_product() -> Value {
        let mut c = json!({"type":"MULTALU27X18","parameters":{"C_SEL":"0"},
            "attributes":{}, "connections":{}, "port_directions":{}});
        for (pin, n, first) in [
            ("A", 27, 10),
            ("B", 18, 50),
            ("DOUT", 48, 100),
            ("C", 48, 0),
            ("D", 26, 0),
            ("SIA", 27, 0),
            ("CASI", 48, 0),
            ("CLK", 2, 0),
            ("CE", 2, 0),
            ("RESET", 2, 0),
            ("ADDSUB", 2, 0),
            ("ACCSEL", 1, 0),
            ("PSEL", 1, 0),
            ("ASEL", 1, 0),
            ("PADDSUB", 1, 0),
            ("CSEL", 1, 0),
            ("CASISEL", 1, 0),
        ] {
            c["connections"][pin] = if first == 0 {
                json!(vec!["0"; n])
            } else {
                json!((first..first + n).collect::<Vec<_>>())
            };
            c["port_directions"][pin] = json!(if pin == "DOUT" { "output" } else { "input" });
        }
        c
    }

    #[test]
    fn gw5a_only_accepts_a_standalone_signed_product() {
        let mut c = gw5a_product();
        let decode = |c: &Value| unpack(c, 27, false, |v| v.as_str().map(|s| s == "1"));
        let p = decode(&c).unwrap();
        assert_eq!(p["connections"]["Y"][47], 147);
        assert_eq!(p["parameters"]["A_SIGNED"], 1);
        assert_eq!(p["parameters"]["B_WIDTH"], 18);
        for pin in ["C", "D", "ASEL", "CLK", "CASI", "SIA", "ADDSUB", "ACCSEL"] {
            let mut bad = c.clone();
            bad["connections"][pin][0] = json!("1");
            assert!(decode(&bad).is_none());
        }
        c["attributes"]["MULT27X36_AUX"] = json!(1);
        assert!(decode(&c).is_none());
        c["attributes"] = json!({});
        c["parameters"]["OREG_CLK"] = json!("CLK0");
        assert!(decode(&c).is_none());
    }

    #[test]
    fn product_preserves_pin_order_and_rejects_other_modes() {
        let mut c = json!({"type":"MULT9X9","parameters":{},"connections":{},"port_directions":{}});
        for pin in ["CLK", "CE", "RESET", "ASEL", "BSEL", "ASIGN", "BSIGN"] {
            c["connections"][pin] = json!([if pin.ends_with("SIGN") { 3 } else { 2 }]);
            c["port_directions"][pin] = json!("input");
        }
        for (bus, n, start) in [("A", 9, 4), ("B", 9, 13), ("DOUT", 18, 22)] {
            for i in 0..n {
                let key = format!("{bus}{i}");
                c["connections"][&key] = json!([i + start]);
                c["port_directions"][&key] = json!(if bus == "DOUT" { "output" } else { "input" });
            }
        }
        let decode = |cell: &Value| {
            let mut m = json!({"cells":{"m":cell, "lo":{"type":"GOWIN_GND","connections":{"G":[2]}},
                "hi":{"type":"GOWIN_VCC","connections":{"V":[3]}}}});
            products(&mut m, true).map(|_| m["cells"]["m"].clone())
        };
        let result = decode(&c).unwrap();
        assert_eq!(result["parameters"]["B_SIGNED"], 1);
        assert_eq!(result["connections"]["Y"][17], 39);
        c["connections"]["A8"] = json!([7]);
        assert_eq!(decode(&c).unwrap()["connections"]["A"][8], 7);
        for (pin, bit) in [
            ("CLK", 3),
            ("BSEL", 3),
            ("ASIGN", 2),
            ("BSIGN", 14),
            ("SIA0", 18),
        ] {
            let mut other = c.clone();
            other["connections"][pin] = json!([bit]);
            assert!(decode(&other).is_err());
        }
        c["parameters"]["OUT_REG"] = json!("1");
        assert!(decode(&c).is_err());
    }
}
