// SPDX-License-Identifier: MPL-2.0
use super::*;
use serde_json::json;

// OpenXC7's RAMB36 packer mirrors the single active data bit (width 1)
// or parity bit (width 9) onto both halves. Verify that duplicate before
// restoring the unused logical padding pins, independently of synthesis.
fn narrow_inputs(cell: &mut Value, constants: &HashMap<u64, &str>) -> Result<(), String> {
    let Some(width) = cell["parameters"]["WRITE_WIDTH_A"]
        .as_str()
        .and_then(|s| u32::from_str_radix(s, 2).ok())
    else {
        return Ok(());
    };
    let port = match width {
        1 => "DIADI",
        9 => "DIPADIP",
        _ => return Ok(()),
    };
    let ground = cell["connections"]["WEBWEL4"][0]
        .as_u64()
        .filter(|id| constants.get(id) == Some(&"0"))
        .ok_or("Missing RAMB36E1 ground")?;
    let first = format!("{port}0");
    let second = format!("{port}1");
    let original = format!("{port}[0]");
    let bits = &cell["connections"][&first];
    if !bits
        .as_array()
        .is_some_and(|v| v.len() == 1 && v[0].is_u64())
        || bits != &cell["connections"][&second]
        || [&first, &second].iter().any(|pin| {
            cell["port_directions"][pin.as_str()] != "input"
                || cell["attributes"][format!("X_ORIG_PORT_{pin}")] != original
        })
    {
        return Err(format!("Invalid RAMB36E1 duplicate {port} input"));
    }
    cell["connections"][&second] = json!([ground]);
    cell["attributes"][format!("X_ORIG_PORT_{second}")] = json!(format!("{port}[1]"));
    if width == 1 {
        for i in 0..2 {
            let pin = format!("DIPADIP{i}");
            if !cell["connections"][&pin]
                .as_array()
                .is_some_and(Vec::is_empty)
                || cell["port_directions"][&pin] != "input"
                || cell["attributes"][format!("X_ORIG_PORT_{pin}")] != format!("DIPADIP[{i}]")
            {
                return Err(format!(
                    "Unexpected one-bit RAMB36E1 parity connection {pin}"
                ));
            }
            cell["connections"][&pin] = json!([ground]);
        }
    }
    Ok(())
}

// Each half of a RAMB36 has its own physical address and control inputs.
// Coalesce them only after checking both the mapping and the actual wires.
// nextpnr adds eight grounded pins for the high, inactive B write enables.
pub(super) fn merge_planes(cell: &mut Value, constants: &HashMap<u64, &str>) -> Result<(), String> {
    narrow_inputs(cell, constants)?;
    for (port, count) in [
        ("CLKARDCLK", 1),
        ("CLKBWRCLK", 1),
        ("ENARDEN", 1),
        ("ENBWREN", 1),
        ("REGCEAREGCE", 1),
        ("REGCEB", 1),
        ("RSTRAMARSTRAM", 1),
        ("RSTRAMB", 1),
        ("RSTREGARSTREG", 1),
        ("RSTREGB", 1),
        ("ADDRARDADDR", 15),
        ("ADDRBWRADDR", 15),
        ("WEA", 4),
        ("WEBWE", 8),
    ] {
        for i in 0..count {
            let (suffix, logical) = if count == 1 {
                (String::new(), port.to_owned())
            } else {
                (i.to_string(), format!("{port}[{i}]"))
            };
            let low = format!("{port}L{suffix}");
            let high = format!("{port}U{suffix}");
            let wire = cell["connections"][&low]
                .as_array()
                .filter(|w| w.len() == 1)
                .and_then(|w| w[0].as_u64())
                .ok_or_else(|| format!("Missing RAMB36E1 input {low}"))?;
            if cell["connections"][&low] != cell["connections"][&high] {
                return Err(format!("RAMB36E1 halves disagree on {logical}"));
            }
            let tied = port == "WEBWE" && i >= 4;
            for pin in [&low, &high] {
                let orig = &cell["attributes"][format!("X_ORIG_PORT_{pin}")];
                if cell["port_directions"][pin] != "input"
                    || if tied {
                        !orig.is_null() || constants.get(&wire) != Some(&"0")
                    } else {
                        orig.as_str() != Some(logical.as_str())
                    }
                {
                    return Err(format!("Unexpected RAMB36E1 mapping on {pin}"));
                }
            }
            if tied {
                cell["attributes"][format!("X_ORIG_PORT_{low}")] = json!(logical);
            }
            cell["connections"]
                .as_object_mut()
                .ok_or("Missing RAMB36E1 pins")?
                .remove(&high);
        }
    }
    Ok(())
}

// Both sides are imported independently. Besides single-port RAM, accept
// common-clock READ_FIRST configurations with exactly one possible writer.
// See UG473, chapter 1. No mixed-width or independent-clock collisions.
#[derive(Clone, Copy, PartialEq)]
enum Ports {
    Single,
    WriteA,
    WriteB,
    Wide,
}

pub(super) fn convert(cell: &mut Value) -> Result<(), String> {
    let p = &cell["parameters"];
    let large = cell["type"] == "RAMB36E1";
    let halves: usize = if large { 2 } else { 1 };
    let int = |k: &str| p[k].as_str().and_then(|v| u32::from_str_radix(v, 2).ok());
    let full = 18 * halves as u32;
    let widths = [
        "READ_WIDTH_A",
        "WRITE_WIDTH_A",
        "READ_WIDTH_B",
        "WRITE_WIDTH_B",
    ]
    .map(int);
    let (mode, width) = match (p["RAM_MODE"].as_str(), widths) {
        (Some("TDP"), [Some(r), Some(w), Some(0), Some(0)])
            if r == w && (matches!(r, 1 | 2 | 4 | 9 | 18) || r == full) =>
        {
            (Ports::Single, r)
        }
        (Some("TDP"), [Some(0), Some(w), Some(r), Some(0)])
            if r == w && (r == full || (!large && r == 9)) =>
        {
            (Ports::WriteA, r)
        }
        (Some("TDP"), [Some(ra), Some(wa), Some(rb), Some(wb)])
            if [ra, wa, rb, wb] == [full; 4] =>
        {
            (Ports::WriteB, full)
        }
        (Some("SDP"), [Some(36), Some(0), Some(0), Some(36)]) if !large => (Ports::Wide, 36),
        _ => return Err("Unsupported 7-series RAM port widths or mode".into()),
    };
    let dual = mode != Ports::Single;
    if !matches!(
        p["WRITE_MODE_A"].as_str(),
        Some("READ_FIRST" | "WRITE_FIRST" | "NO_CHANGE")
    ) || (dual
        && (p["WRITE_MODE_A"] != "READ_FIRST"
            || p["WRITE_MODE_B"] != "READ_FIRST"
            || p.get("RDADDR_COLLISION_HWCONFIG")
                .is_some_and(|v| v != "DELAYED_WRITE")))
        || (large
            && (p["RAM_EXTENSION_A"] != "NONE"
                || p["RAM_EXTENSION_B"] != "NONE"
                || ["EN_ECC_READ", "EN_ECC_WRITE"]
                    .iter()
                    .any(|k| p.get(*k).is_some_and(|v| v != "FALSE"))))
        || p.get("INIT_FILE").is_some_and(|f| f != "NONE")
        || ["DOA_REG", "DOB_REG"].iter().any(|k| int(k) != Some(0))
    {
        return Err(
            "Unsupported 7-series RAM register, initialization, cascade, ECC or write mode".into(),
        );
    }
    let chunks = |prefix: &str, n: usize| -> Result<String, String> {
        let mut bits = String::new();
        for i in (0..n).rev() {
            let v = p[format!("{prefix}_{i:02X}")]
                .as_str()
                .filter(|v| v.len() == 256 && v.bytes().all(|b| b"01x".contains(&b)))
                .ok_or("Invalid RAM initial contents")?;
            bits.push_str(v);
        }
        Ok(bits)
    };
    let mut ports = cell["connections"].clone();
    if large {
        for (pin, bits) in ports.as_object().ok_or("Missing RAMB36E1 connections")? {
            if !matches!(
                pin.as_str(),
                "CLKARDCLK"
                    | "ENARDEN"
                    | "ADDRARDADDR"
                    | "DIADI"
                    | "DIPADIP"
                    | "DOADO"
                    | "DOPADOP"
                    | "WEA"
                    | "CLKBWRCLK"
                    | "ENBWREN"
                    | "ADDRBWRADDR"
                    | "DIBDI"
                    | "DIPBDIP"
                    | "DOBDO"
                    | "DOPBDOP"
                    | "WEBWE"
                    | "REGCEAREGCE"
                    | "REGCEB"
                    | "RSTRAMARSTRAM"
                    | "RSTRAMB"
                    | "RSTREGARSTREG"
                    | "RSTREGB"
            ) && !bits.as_array().is_some_and(Vec::is_empty)
            {
                return Err(format!("Unsupported RAMB36E1 connection {pin}"));
            }
        }
    }
    for key in p.as_object().ok_or("Missing RAM parameters")?.keys() {
        if let Some(pin) = key
            .strip_prefix("IS_")
            .and_then(|s| s.strip_suffix("_INVERTED"))
        {
            let wire = ports
                .get_mut(pin)
                .and_then(Value::as_array_mut)
                .filter(|v| v.len() == 1)
                .map(|v| &mut v[0])
                .ok_or_else(|| format!("Invalid RAM inversion pin {pin}"))?;
            match (int(key), wire.as_str()) {
                (Some(0), _) => {}
                (Some(1), Some("0")) => *wire = json!("1"),
                (Some(1), Some("1")) => *wire = json!("0"),
                _ => return Err(format!("Unsupported RAM inversion {key}")),
            }
        }
    }
    if !dual && ports["ENBWREN"] != json!(["0"]) {
        return Err("Active RAM input ENBWREN".into());
    }
    for name in ["RSTRAMARSTRAM", "RSTRAMB", "RSTREGARSTREG", "RSTREGB"] {
        if ports[name] != json!(["0"]) {
            return Err(format!("Active RAM input {name}"));
        }
    }
    let mut pins = json!({});
    let mut dirs = json!({});
    let mut expected = vec![
        ("CLKARDCLK", 1),
        ("ENARDEN", 1),
        ("ADDRARDADDR", if large { 16 } else { 14 }),
        ("DIADI", 16 * halves),
        ("DIPADIP", 2 * halves),
        ("WEA", 2 * halves),
        ("DOADO", 16 * halves),
        ("DOPADOP", 2 * halves),
        ("DOBDO", 16 * halves),
        ("DOPBDOP", 2 * halves),
    ];
    if dual {
        expected.extend([
            ("CLKBWRCLK", 1),
            ("ENBWREN", 1),
            ("ADDRBWRADDR", if large { 16 } else { 14 }),
            ("DIBDI", 16 * halves),
            ("DIPBDIP", 2 * halves),
            ("WEBWE", 4 * halves),
        ]);
    }
    for (k, n) in expected {
        if ports[k].as_array().is_none_or(|v| v.len() != n) {
            return Err(format!("Incomplete RAM pin {k}"));
        }
        pins[k] = ports[k].clone();
        dirs[k] = json!(if k.starts_with("DO") {
            "output"
        } else {
            "input"
        });
    }
    if dual
        && (pins["CLKARDCLK"] != pins["CLKBWRCLK"]
            || !pins["CLKARDCLK"][0].is_u64()
            || (large && pins["ADDRBWRADDR"][15] != "1"))
    {
        return Err("Expected a common RAM clock and no port B cascade".into());
    }
    let disabled_b = ports["WEBWE"] == json!(vec!["0"; 4 * halves]);
    let disabled_a = pins["WEA"] == json!(vec!["0"; 2 * halves]);
    let valid_writer = match mode {
        Ports::Single => disabled_b,
        Ports::WriteA => disabled_b,
        Ports::WriteB => {
            // RAMB18's unused B enables are replicated by the mapper.
            // Accept tied whole-word writes only in this configuration.
            let enables = pins["WEBWE"].as_array().unwrap();
            disabled_a
                && enables[..4].iter().all(|bit| bit == &enables[0])
                && enables[4..].iter().all(|bit| bit == "0")
        }
        Ports::Wide => disabled_a,
    };
    if !valid_writer {
        return Err("Unsupported RAM port enables or concurrent writers".into());
    }
    if width != full
        && pins["WEA"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v != &pins["WEA"][0])
    {
        return Err("Narrow Artix-7 RAM requires tied write enables".into());
    }
    if large && pins["ADDRARDADDR"][15] != "1" {
        return Err("Unsupported RAMB36E1 cascade address".into());
    }
    for key in ["INIT_A", "INIT_B"] {
        if !p[key]
            .as_str()
            .is_some_and(|s| s.len() >= 18 * halves && s.bytes().all(|b| b"01x".contains(&b)))
        {
            return Err(format!("Invalid RAM output initialization {key}"));
        }
    }
    let mut parameters = json!({"HALVES":format!("{halves:032b}"),"DATA":chunks("INIT",64*halves)?,"PARITY":chunks("INITP",8*halves)?,
        "WIDTH":format!("{width:032b}"), "WRITE_MODE":p["WRITE_MODE_A"],
        "INIT_A":p["INIT_A"],"INIT_B":p["INIT_B"]});
    let kind = if dual {
        parameters["WRITE_A"] = json!(if mode == Ports::WriteA { "1" } else { "0" });
        parameters["WIDE"] = json!(if mode == Ports::Wide { "1" } else { "0" });
        "FPGAFLOW_X7_BRAM_DUAL"
    } else {
        "FPGAFLOW_X7_BRAM"
    };
    *cell = json!({"type":kind,"hide_name":cell["hide_name"],
        "parameters":parameters,"attributes":{},"port_directions":dirs,"connections":pins});
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn single_port_ram_width_and_collision_policy_survive_normalization() {
        let mut cell = json!({
            "parameters": {
                "RAM_MODE":"TDP","WRITE_MODE_A":"READ_FIRST",
                "DOA_REG":"0","DOB_REG":"0","READ_WIDTH_B":"0","WRITE_WIDTH_B":"0",
                "INIT_A":"0".repeat(18),"INIT_B":"0".repeat(18)
            },
            "connections": {
                "ENBWREN":["0"],"RSTRAMARSTRAM":["0"],"RSTRAMB":["0"],
                "RSTREGARSTREG":["0"],"RSTREGB":["0"],"WEBWE":["0","0","0","0"],
                "CLKARDCLK":[2],"ENARDEN":[3],"WEA":[4,4],
                "DIADI":vec![5;16],"DIPADIP":[6,7],"ADDRARDADDR":vec![8;14],
                "DOADO":vec![9;16],"DOPADOP":[10,11],"DOBDO":vec![12;16],"DOPBDOP":[13,14]
            }
        });
        for (prefix, n) in [("INIT", 64), ("INITP", 8)] {
            for i in 0..n {
                cell["parameters"][format!("{prefix}_{i:02X}")] = json!(format!("{i:0256b}"));
            }
        }
        for width in [1, 2, 4, 9, 18] {
            let bits = format!("{width:032b}");
            for mode in ["READ_FIRST", "WRITE_FIRST", "NO_CHANGE"] {
                cell["parameters"]["READ_WIDTH_A"] = json!(bits);
                cell["parameters"]["WRITE_WIDTH_A"] = json!(bits);
                cell["parameters"]["WRITE_MODE_A"] = json!(mode);
                let mut model = cell.clone();
                convert(&mut model).unwrap();
                assert_eq!(model["parameters"]["WIDTH"], bits);
                assert_eq!(model["parameters"]["WRITE_MODE"], mode);
                assert!(model["parameters"]["PARITY"]
                    .as_str()
                    .unwrap()
                    .starts_with(&format!("{:0256b}", 7)));
            }
        }
        cell["parameters"]["READ_WIDTH_A"] = json!("1001");
        assert!(convert(&mut cell).is_err());
        cell["parameters"]["WRITE_WIDTH_A"] = json!("1001");
        cell["connections"]["WEA"] = json!([4, 5]);
        assert!(convert(&mut cell)
            .unwrap_err()
            .contains("tied write enables"));
        cell["connections"]["WEA"] = json!([4, 4]);
        cell["parameters"]["INIT_FILE"] = json!("other.mem");
        assert!(convert(&mut cell).is_err());
    }

    #[test]
    fn narrow_ram36_checks_mirrored_parity_before_padding() {
        let c = json!({
            "parameters":{"WRITE_WIDTH_A":"1001"},
            "connections":{"DIPADIP0":[7],"DIPADIP1":[7],"WEBWEL4":[8]},
            "port_directions":{"DIPADIP0":"input","DIPADIP1":"input"},
            "attributes":{"X_ORIG_PORT_DIPADIP0":"DIPADIP[0]","X_ORIG_PORT_DIPADIP1":"DIPADIP[0]"}
        });
        let mut duplicated = c.clone();
        let constants = HashMap::from([(8, "0")]);
        narrow_inputs(&mut duplicated, &constants).unwrap();
        assert_eq!(duplicated["connections"]["DIPADIP1"], json!([8]));
        assert_eq!(
            duplicated["attributes"]["X_ORIG_PORT_DIPADIP1"],
            "DIPADIP[1]"
        );
        let mut broken = c;
        broken["connections"]["DIPADIP1"] = json!([9]);
        assert!(narrow_inputs(&mut broken, &constants).is_err());
    }

    #[test]
    fn refuses_ram36_with_divergent_controls_or_cascade() {
        let mut cell = json!({
            "type":"RAMB36E1_RAMB36E1",
            "connections":{"CLKARDCLKL":[3],"CLKARDCLKU":[4]},
            "port_directions":{"CLKARDCLKL":"input","CLKARDCLKU":"input"},
            "attributes":{"X_ORIG_PORT_CLKARDCLKL":"CLKARDCLK","X_ORIG_PORT_CLKARDCLKU":"CLKARDCLK"}
        });
        assert!(merge_planes(&mut cell, &HashMap::new())
            .unwrap_err()
            .contains("halves disagree"));
        cell["connections"]["CLKARDCLKU"] = json!([3]);
        cell["attributes"]["X_ORIG_PORT_CLKARDCLKU"] = json!("CLKBWRCLK");
        assert!(merge_planes(&mut cell, &HashMap::new())
            .unwrap_err()
            .contains("mapping"));
        let mut m = json!({"type":"RAMB36E1","parameters":{
            "RAM_MODE":"TDP","WRITE_MODE_A":"READ_FIRST","READ_WIDTH_A":"100100","WRITE_WIDTH_A":"100100",
            "DOA_REG":"0","DOB_REG":"0","READ_WIDTH_B":"0","WRITE_WIDTH_B":"0",
            "RAM_EXTENSION_A":"UPPER","RAM_EXTENSION_B":"NONE"
        },"connections":{"CASCADEINA":[2]}});
        assert!(convert(&mut m).unwrap_err().contains("cascade"));
        m["parameters"]["RAM_EXTENSION_A"] = json!("NONE");
        assert!(convert(&mut m).unwrap_err().contains("CASCADEINA"));
        m["parameters"]["EN_ECC_READ"] = json!("TRUE");
        assert!(convert(&mut m).unwrap_err().contains("ECC"));
    }

    #[test]
    fn dual_port_requires_one_writer_common_clock_and_read_first() {
        let mut cell = json!({
            "type":"RAMB18E1",
            "parameters": {
                "RAM_MODE":"TDP","WRITE_MODE_A":"READ_FIRST","WRITE_MODE_B":"READ_FIRST",
                "DOA_REG":"0","DOB_REG":"0","READ_WIDTH_A":"10010","WRITE_WIDTH_A":"10010",
                "READ_WIDTH_B":"10010","WRITE_WIDTH_B":"10010",
                "INIT_A":"0".repeat(18),"INIT_B":"0".repeat(18)
            },
            "connections": {
                "CLKARDCLK":[2],"CLKBWRCLK":[2],"ENARDEN":[3],"ENBWREN":[4],
                "RSTRAMARSTRAM":["0"],"RSTRAMB":["0"],"RSTREGARSTREG":["0"],"RSTREGB":["0"],
                "WEA":["0","0"],"WEBWE":[5,5,5,5],
                "DIADI":vec![6;16],"DIPADIP":[7,8],"ADDRARDADDR":vec![9;14],
                "DIBDI":vec![10;16],"DIPBDIP":[11,12],"ADDRBWRADDR":vec![13;14],
                "DOADO":vec![14;16],"DOPADOP":[15,16],"DOBDO":vec![17;16],"DOPBDOP":[18,19]
            }
        });
        for (prefix, n) in [("INIT", 64), ("INITP", 8)] {
            for i in 0..n {
                cell["parameters"][format!("{prefix}_{i:02X}")] = json!(format!("{i:0256b}"));
            }
        }
        let mut valid = cell.clone();
        convert(&mut valid).unwrap();
        assert_eq!(valid["type"], "FPGAFLOW_X7_BRAM_DUAL");
        assert_eq!(valid["connections"]["WEBWE"], json!([5, 5, 5, 5]));
        for (group, name, bad) in [
            ("connections", "CLKBWRCLK", json!([6])),
            ("connections", "ADDRBWRADDR", json!([8])),
            ("connections", "WEA", json!([6, 6])),
            ("connections", "WEBWE", json!([5, 5, 6, 5])),
            ("parameters", "READ_WIDTH_B", json!("1001")),
            ("parameters", "WRITE_MODE_B", json!("WRITE_FIRST")),
            (
                "parameters",
                "RDADDR_COLLISION_HWCONFIG",
                json!("PERFORMANCE"),
            ),
        ] {
            let mut broken = cell.clone();
            broken[group][name] = bad;
            assert!(convert(&mut broken).is_err(), "{name}");
        }
        let p = &mut cell["parameters"];
        p["RAM_MODE"] = json!("SDP");
        p["READ_WIDTH_A"] = json!("100100");
        p["WRITE_WIDTH_A"] = json!("0");
        p["READ_WIDTH_B"] = json!("0");
        p["WRITE_WIDTH_B"] = json!("100100");
        cell["connections"]["WEBWE"] = json!([5, 6, 7, "0"]);
        convert(&mut cell).unwrap();
        assert_eq!(cell["parameters"]["WIDE"], "1");
        assert_eq!(cell["connections"]["WEBWE"], json!([5, 6, 7, "0"]));
    }

    #[test]
    fn unsupported_memory_modes_fail_closed() {
        let mut unsupported = json!({"parameters":{"RAM_MODE":"SDP"}});
        assert!(convert(&mut unsupported).is_err());
        let mut active = json!({"parameters":{
            "RAM_MODE":"TDP","WRITE_MODE_A":"READ_FIRST","READ_WIDTH_A":"10010","WRITE_WIDTH_A":"10010",
            "DOA_REG":"0","DOB_REG":"0","READ_WIDTH_B":"0","WRITE_WIDTH_B":"0"},
            "connections":{"ENBWREN":["1"]}});
        assert!(convert(&mut active).unwrap_err().contains("ENBWREN"));
    }
}
