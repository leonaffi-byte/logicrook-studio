// SPDX-License-Identifier: MPL-2.0
//! Translate nextpnr's ECP5 DP16KD pins to the same ECP5_EBR model used
//! for decoded bitstreams. Keep the raw routed JSON intact for inspection.
use serde_json::{json, Value};

// The Yosys map uses 64 slices of 16 padded 18-bit pairs. Refuse partial
// parameter sets, undocumented modes or undefined contents rather than
// manufacturing values. Data starts at the least significant end of slice 0.
fn parameters(raw: &Value) -> Option<Value> {
    let mut source = raw.as_object()?.clone();
    let mut data = String::with_capacity(18432);
    for slot in (0..64).rev() {
        let init = source.remove(&format!("INITVAL_{slot:02X}"))?;
        let bits = init.as_str()?;
        if bits.len() != 320 || !bits.bytes().all(|b| matches!(b, b'0' | b'1')) {
            return None;
        }
        for pair in bits.as_bytes().chunks_exact(20) {
            if !pair.starts_with(b"00") {
                return None;
            }
            data.push_str(std::str::from_utf8(&pair[2..]).ok()?);
        }
    }
    let mut params = json!({"INIT_DATA":data});
    let reset = source.remove("RESETMODE")?;
    if !matches!(reset.as_str()?, "SYNC" | "ASYNC")
        || source.remove("ASYNC_RESET_RELEASE")? != reset
        || source.remove("GSR")? != "DISABLED"
    {
        return None;
    }
    params["RESETMODE"] = reset;
    // nextpnr configures two 36-bit ports as PDPW16KD, where A only writes and B only reads.
    let wide = ["A", "B"].iter().all(|port| {
        source.get(&format!("DATA_WIDTH_{port}")).is_some_and(|width| *width == format!("{:032b}", 36))
    });
    if wide {
        params["MODE"] = json!("PDPW16KD");
        params["DATA_WIDTH_R"] = json!("36");
    }
    for port in ["A", "B"] {
        let width = format!("DATA_WIDTH_{port}");
        let value = source.remove(&width)?;
        let bits = value.as_str()?;
        let n = u32::from_str_radix(bits, 2).ok()?;
        if bits.len() != 32 || !(wide || matches!(n, 1 | 2 | 4 | 9 | 18)) {
            return None;
        }
        // In Yosys JSON a space distinguishes the string "1" from a bit.
        params[&width] = json!(if n == 1 {
            "1 ".to_owned()
        } else {
            n.to_string()
        });
        let decode = format!("CSDECODE_{port}");
        let value = source.remove(&decode)?;
        let bits = value.as_str()?.strip_prefix("0b")?;
        if bits.len() != 3 || !bits.bytes().all(|b| matches!(b, b'0' | b'1')) {
            return None;
        }
        params[&decode] = json!(bits);
        let reg = format!("REGMODE_{port}");
        let write = format!("WRITEMODE_{port}");
        let clk = format!("CLK{port}MUX");
        params[&reg] = source.remove(&reg)?;
        params[&write] = match source.remove(&write) {
            None if wide => json!("NORMAL"),
            mode => mode?,
        };
        params[&clk] = source.remove(&clk)?;
        if !matches!(params[&reg].as_str()?, "NOREG" | "OUTREG")
            || !matches!(
                params[&write].as_str()?,
                "NORMAL" | "READBEFOREWRITE" | "WRITETHROUGH"
            )
            || (wide && params[&write] != "NORMAL")
            || (params[&clk] != format!("CLK{port}") && params[&clk] != "INV")
        {
            return None;
        }
    }
    source.is_empty().then_some(params)
}

// nextpnr ecp5/bitstream.cc ties open control pins high before their
// inversion mux. Data and address pins use the explicit CIB tie or zero.
// A routed clock keeps its polarity parameter on both sides of the proof.
pub(super) fn convert(cell: &Value, routed: bool) -> Option<(Value, usize)> {
    if cell["type"] != "DP16KD" {
        return None;
    }
    let mut result = cell.clone();
    let mut tied = 0;
    let mut count = 0;
    for side in ["A", "B"] {
        for (prefix, lanes) in [
            ("AD", 14),
            ("DI", 18),
            ("DO", 18),
            ("CS", 3),
            ("CE", 1),
            ("OCE", 1),
            ("WE", 1),
            ("RST", 1),
            ("CLK", 1),
        ] {
            for bit in 0..lanes {
                let pin = if lanes == 1 {
                    format!("{prefix}{side}")
                } else {
                    format!("{prefix}{side}{bit}")
                };
                let output = prefix == "DO";
                if cell["port_directions"][&pin] != (if output { "output" } else { "input" }) {
                    return None;
                }
                count += 1;
                let bits = cell["connections"][&pin].as_array()?;
                if !bits.is_empty() || !routed || output {
                    if bits.len() != 1 {
                        return None;
                    }
                    continue;
                }
                let mux = format!("{pin}MUX");
                let high = if prefix == "CLK" {
                    // A tied clock with no explicit mux is ambiguous.
                    result["parameters"][&mux].as_str()?;
                    true
                } else {
                    let choice = result["parameters"].as_object_mut()?.remove(&mux);
                    let select = match choice.as_ref() {
                        Some(value) => Some(value.as_str()?.trim_end()),
                        None => None,
                    };
                    match (prefix, select) {
                        ("AD" | "DI", None | Some("0")) => false,
                        ("AD" | "DI", Some("1")) => true,
                        ("AD" | "DI", _) => return None,
                        (_, Some("INV")) => false,
                        (_, Some(name)) if name == pin => true,
                        (_, None) => matches!(prefix, "CE" | "OCE"),
                        _ => return None,
                    }
                };
                result["connections"][&pin] = if high { json!(["1"]) } else { json!(["0"]) };
                tied += 1;
            }
        }
    }
    if cell["connections"].as_object()?.len() != count
        || cell["port_directions"].as_object()?.len() != count
    {
        return None;
    }
    result["parameters"] = parameters(&result["parameters"])?;
    if result["parameters"]["MODE"] == "PDPW16KD"
        && (result["connections"]["WEA"] != json!(["1"]) || result["connections"]["WEB"] != json!(["0"]))
    {
        return None;
    }
    result["type"] = json!("ECP5_EBR");
    Some((result, tied))
}

#[cfg(test)]
pub(super) fn fixture() -> Value {
    let mut ram = json!({
        "type":"DP16KD", "connections":{}, "port_directions":{},
        "parameters":{"RESETMODE":"ASYNC","ASYNC_RESET_RELEASE":"ASYNC","GSR":"DISABLED"}
    });
    for slot in 0..64 {
        // Different patterns at both ends of every padded slice.
        ram["parameters"][format!("INITVAL_{slot:02X}")] = json!(format!(
            "{:020b}{}{:020b}",
            127 - slot,
            "0".repeat(280),
            slot + 1
        ));
    }
    let mut id = 2;
    for p in ["A", "B"] {
        for (key, val) in [
            ("DATA_WIDTH_", format!("{:032b}", 9)),
            ("CSDECODE_", "0b000".into()),
            ("REGMODE_", "NOREG".into()),
            ("WRITEMODE_", "NORMAL".into()),
        ] {
            ram["parameters"][format!("{key}{p}")] = json!(val);
        }
        ram["parameters"][format!("CLK{p}MUX")] = json!(format!("CLK{p}"));
        for (base, n) in [
            ("AD", 14),
            ("DI", 18),
            ("DO", 18),
            ("CS", 3),
            ("CE", 1),
            ("OCE", 1),
            ("WE", 1),
            ("RST", 1),
            ("CLK", 1),
        ] {
            for i in 0..n {
                let pin = if n == 1 {
                    format!("{base}{p}")
                } else {
                    format!("{base}{p}{i}")
                };
                ram["port_directions"][&pin] = json!(if base == "DO" { "output" } else { "input" });
                ram["connections"][pin] = json!([id]);
                id += 1;
            }
        }
    }
    ram
}

#[cfg(test)]
pub(super) mod tests {
    use super::*;

    #[test]
    fn every_init_slice_keeps_order_and_drops_only_padding() {
        let mut ram = fixture();
        let (decoded, tied) = convert(&ram, false).unwrap();
        assert_eq!(tied, 0);
        let data = decoded["parameters"]["INIT_DATA"].as_str().unwrap();
        assert_eq!(data.len(), 18432);
        for slot in 0..64 {
            let start = (63 - slot) * 288;
            assert_eq!(
                data[start..start + 288],
                format!("{:018b}{}{:018b}", 127 - slot, "0".repeat(252), slot + 1)
            );
        }
        for val in ["0".repeat(319), "x".repeat(320), "1".repeat(320)] {
            ram["parameters"]["INITVAL_0F"] = json!(val);
            assert!(convert(&ram, true).is_none());
        }
        ram["parameters"]
            .as_object_mut()
            .unwrap()
            .remove("INITVAL_0F");
        assert!(convert(&ram, true).is_none());
    }

    #[test]
    fn only_routed_inputs_accept_known_fabric_ties() {
        let mut ram = fixture();
        for pin in ["DIA3", "ADA0", "WEB", "RSTA", "OCEB"] {
            ram["connections"][pin] = json!([]);
        }
        ram["parameters"]["DIA3MUX"] = json!("1 ");
        ram["parameters"]["WEBMUX"] = json!("INV");
        ram["parameters"]["RSTAMUX"] = json!("RSTA");
        assert!(convert(&ram, false).is_none());
        let (decoded, n) = convert(&ram, true).unwrap();
        assert_eq!(n, 5);
        for (pin, expected) in [
            ("DIA3", "1"),
            ("ADA0", "0"),
            ("WEB", "0"),
            ("RSTA", "1"),
            ("OCEB", "1"),
        ] {
            assert_eq!(decoded["connections"][pin], json!([expected]));
        }
        for (param, value) in [
            ("GSR", "ENABLED"),
            ("CLKAMUX", "UNKNOWN"),
            ("DIA3MUX", "INV"),
            ("DATA_WIDTH_A", "100100"),
            ("WRITEMODE_A", "OTHER"),
        ] {
            let mut bad = ram.clone();
            bad["parameters"][param] = json!(value);
            assert!(convert(&bad, true).is_none());
        }
    }
    /// The only use of 36 bits that nextpnr writes as PDPW16KD: A writes, B reads.
    pub(in super::super) fn wide() -> Value {
        let mut ram = fixture();
        let params = ram["parameters"].as_object_mut().unwrap();
        for port in ["A", "B"] {
            params.insert(format!("DATA_WIDTH_{port}"), json!(format!("{:032b}", 36)));
            params.remove(&format!("WRITEMODE_{port}"));
        }
        ram["connections"]["WEA"] = json!(["1"]);
        ram["connections"]["WEB"] = json!(["0"]);
        ram
    }

    #[test]
    fn thirty_six_bits_use_one_write_and_one_read_port() {
        let ram = wide();
        let (decoded, _) = convert(&ram, true).unwrap();
        assert_eq!(decoded["parameters"]["MODE"], "PDPW16KD");
        assert_eq!(decoded["parameters"]["DATA_WIDTH_R"], "36");
        assert_eq!(decoded["parameters"]["WRITEMODE_A"], "NORMAL");
        assert!(convert(&fixture(), true).unwrap().0["parameters"].get("MODE").is_none());
        // The model ignores these pins in this mode, so any other value is refused.
        for (pin, value) in [("WEA", json!(["0"])), ("WEA", json!([7])), ("WEB", json!(["1"])), ("WEB", json!([7]))] {
            let mut bad = ram.clone();
            bad["connections"][pin] = value;
            assert!(convert(&bad, true).is_none(), "{pin}");
        }
        for (param, value) in [
            ("DATA_WIDTH_A", json!(format!("{:032b}", 18))),
            ("DATA_WIDTH_B", json!(format!("{:032b}", 18))),
            ("WRITEMODE_A", json!("WRITETHROUGH")),
            ("WRITEMODE_B", json!("READBEFOREWRITE")),
        ] {
            let mut bad = ram.clone();
            bad["parameters"][param] = value;
            assert!(convert(&bad, true).is_none(), "{param}");
        }
        for port in ["A", "B"] {
            let mut bad = ram.clone();
            bad["parameters"].as_object_mut().unwrap().remove(&format!("DATA_WIDTH_{port}"));
            assert!(convert(&bad, true).is_none(), "no width on {port}");
        }
        // Outside this mode a missing write mode is still not guessed.
        let mut narrow = fixture();
        narrow["parameters"].as_object_mut().unwrap().remove("WRITEMODE_A");
        assert!(convert(&narrow, true).is_none());
    }
}
