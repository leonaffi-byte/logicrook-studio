// SPDX-License-Identifier: MPL-2.0
//! Check copies only. The bitstream packer still consumes the exact nextpnr JSON.
//! nextpnr pack_bsram.cc preserves the x9 lane order but renames SPX9
//! to SP and splits AD/BLKSEL/DI/DO into scalar pins. See Gowin UG285.
use serde_json::{json, Value};
use std::collections::HashSet;

const MODEL: &str = "FPGAFLOW_GW_SP9";
const PORTS: &[(&str, usize)] = &[
    ("CLK", 1),
    ("CE", 1),
    ("OCE", 1),
    ("RESET", 1),
    ("WRE", 1),
    ("BLKSEL", 3),
    ("AD", 14),
    ("DI", 36),
    ("DO", 36),
];

// Accept only the exact configuration implemented by sp9.v. Do not
// collapse different memory contents or a different write/read mode.
fn configuration(params: &Value) -> Option<()> {
    if params.as_object()?.len() != 69
        || params["BIT_WIDTH"] != "00000000000000000000000000001001"
        || params["RESET_MODE"] != "ASYNC"
        || params["WRITE_MODE"] != "00000000000000000000000000000000"
        || params["READ_MODE"] != "0"
        || params["BLK_SEL"] != "000"
    {
        return None;
    }
    for i in 0..64 {
        let bits = params[format!("INIT_RAM_{i:02X}")].as_str()?;
        if bits.len() != 288 || !bits.bytes().all(|b| b == b'0') {
            return None;
        }
    }
    Some(())
}

fn consumers(module: &Value) -> Option<HashSet<u64>> {
    let mut used = HashSet::new();
    for port in module["ports"].as_object()?.values() {
        used.extend(port["bits"].as_array()?.iter().filter_map(Value::as_u64));
    }
    for cell in module["cells"].as_object()?.values() {
        for (key, pins) in cell["connections"].as_object()? {
            if cell["port_directions"][key] != "output" {
                used.extend(pins.as_array()?.iter().filter_map(Value::as_u64));
            }
        }
    }
    Some(used)
}

fn convert(
    cell: &mut Value,
    routed: bool,
    used: &HashSet<u64>,
    low: &Value,
    high: &Value,
) -> Option<()> {
    configuration(&cell["parameters"])?;
    let count = if routed { 94 } else { PORTS.len() };
    if cell["connections"].as_object()?.len() != count
        || cell["port_directions"].as_object()?.len() != count
        || (routed && cell["attributes"]["BSRAM_SUBTYPE"] != "X9")
    {
        return None;
    }
    let mut pins = json!({});
    let mut dirs = json!({});
    for &(port, width) in PORTS {
        let dir = if port == "DO" { "output" } else { "input" };
        let mut bits = Vec::with_capacity(width);
        let split = routed && width > 1;
        for i in 0..if split { width } else { 1 } {
            let pin = if split {
                format!("{port}{i}")
            } else {
                port.to_owned()
            };
            if cell["port_directions"][&pin] != dir {
                return None;
            }
            let value = cell["connections"][&pin].as_array()?;
            if split && pin == "DI8" && value.is_empty() {
                bits.push(json!("x"));
            } else if value.len() == if split { 1 } else { width } {
                bits.extend_from_slice(value);
            } else {
                return None;
            }
        }
        pins[port] = Value::Array(bits);
        dirs[port] = json!(dir);
    }
    // No outputs outside this mode may drive logic or primary ports.
    // A padding DI8 may float only if DO8 also has no consumer. Keep
    // every address, clock, enable, select and connected data bit in SAT.
    let read = pins["DO"].as_array()?;
    if read.iter().any(|b| !b.is_u64())
        || read[9..]
            .iter()
            .any(|b| used.contains(&b.as_u64().unwrap()))
        || pins["RESET"] != *low
        || pins["OCE"] != *high
    {
        return None;
    }
    if pins["DI"][8] == "x" {
        if used.contains(&read[8].as_u64()?) {
            return None;
        }
        pins["DI"][8] = json!("0");
    }
    pins["DO"].as_array_mut()?.truncate(9);
    if pins.as_object()?.values().any(|v| {
        v.as_array()
            .unwrap()
            .iter()
            .any(|x| !x.is_u64() && x != "0" && x != "1")
    }) {
        return None;
    }
    cell["type"] = json!(MODEL);
    cell["connections"] = pins;
    cell["port_directions"] = dirs;
    cell["parameters"] = json!({});
    Some(())
}

pub(super) fn normalize(m: &mut Value, routed: bool) -> Result<bool, String> {
    let cells = m["cells"].as_object().ok_or("Missing Gowin cells")?;
    let mut names = Vec::new();
    for (name, cell) in cells {
        match cell["type"].as_str() {
            Some(MODEL) => return Err("Reserved internal BSRAM model name".into()),
            Some("SP") if routed => names.push(name.clone()),
            Some("SPX9") if !routed => names.push(name.clone()),
            Some("SPX9" | "SP") => return Err(format!("Unsupported single-port BSRAM at {name}")),
            _ => {}
        }
    }
    if names.is_empty() {
        return Ok(false);
    }
    let supply = |ty: &str, pin: &str| -> Result<Value, String> {
        let mut matches = cells.values().filter(|c| c["type"] == ty);
        let first = matches
            .next()
            .ok_or_else(|| format!("Missing {ty} supply for BSRAM"))?;
        let net = &first["connections"][pin];
        if matches.next().is_some() || !net[0].is_u64() || net.as_array().map(Vec::len) != Some(1) {
            return Err(format!("Ambiguous {ty} supply for BSRAM"));
        }
        Ok(net.clone())
    };
    let low = supply("GND", "G")?;
    let high = supply("VCC", "V")?;
    if low == high {
        return Err("Shorted BSRAM supply nets".into());
    }
    let used = consumers(m).ok_or("Invalid Gowin connections")?;
    for name in names {
        convert(&mut m["cells"][&name], routed, &used, &low, &high)
            .ok_or_else(|| format!("Unsupported single-port BSRAM mode or wiring at {name}"))?;
    }
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::*;

    fn fixture() -> Value {
        let mut params = json!({"READ_MODE":"0","RESET_MODE":"ASYNC","BLK_SEL":"000",
            "BIT_WIDTH": format!("{:032b}",9), "WRITE_MODE":"0".repeat(32)});
        for i in 0..64 {
            params[format!("INIT_RAM_{i:02X}")] = json!("0".repeat(288));
        }
        let mut cell = json!({"type":"SP","parameters":params,"attributes":{"BSRAM_SUBTYPE":"X9"},
            "connections":{}, "port_directions":{}});
        for &(port, width) in PORTS {
            for i in 0..width {
                let key = if width == 1 {
                    port.to_owned()
                } else {
                    format!("{port}{i}")
                };
                cell["connections"][&key] = match port {
                    "DO" => json!([i + 100]),
                    "DI" if i == 8 => json!([]),
                    "RESET" => json!([2]),
                    "OCE" => json!([3]),
                    _ => json!([i + 4]),
                };
                cell["port_directions"][key] = json!(if port == "DO" { "output" } else { "input" });
            }
        }
        json!({"ports":{"led":{"bits":[100]}}, "cells":{"mem":cell,
            "g":{"type":"GND","connections":{"G":[2]},"port_directions":{"G":"output"}},
            "v":{"type":"VCC","connections":{"V":[3]},"port_directions":{"V":"output"}}}})
    }

    #[test]
    fn reject_unknown_modes_missing_pins_and_observed_padding() {
        let mut good = fixture();
        assert_eq!(normalize(&mut good, true), Ok(true));
        let ports = &good["cells"]["mem"]["connections"];
        assert_eq!(ports["DI"][8], "0");
        assert_eq!(ports["DO"][8], 108);
        assert_eq!(ports["AD"][13], 17);
        for (field, key, value) in [
            ("parameters", "INIT_RAM_32", json!("1".repeat(288))),
            ("parameters", "INIT_RAM_01", json!("0".repeat(256))),
            ("parameters", "RESET_MODE", json!("SYNC")),
            ("parameters", "BIT_WIDTH", json!(format!("{:032b}", 18))),
            ("parameters", "BLK_SEL", json!("001")),
            ("parameters", "WRITE_MODE", json!("01")),
            ("parameters", "READ_MODE", json!("1")),
            ("attributes", "BSRAM_SUBTYPE", json!("")),
            ("port_directions", "DO2", json!("input")),
            ("connections", "RESET", json!([3])),
            ("connections", "OCE", json!([2])),
            ("connections", "DI7", json!([])),
            ("connections", "AD3", json!(["x"])),
            ("connections", "CLK", json!([2, 3])),
        ] {
            let mut m = fixture();
            m["cells"]["mem"][field][key] = value;
            assert!(normalize(&mut m, true).is_err(), "{key}");
        }
        for bit in [108, 109, 135] {
            let mut m = fixture();
            m["ports"]["led"]["bits"] = json!([bit]);
            assert!(normalize(&mut m, true).is_err(), "output {bit}");
            let mut m = fixture();
            m["cells"]["mem"]["connections"]["WRE"] = json!([bit]);
            assert!(normalize(&mut m, true).is_err(), "feedback {bit}");
        }
    }

    #[test]
    #[ignore = "requires FPGAFLOW_SCOPE_TANG containing the analyzer build's synth.json and post_pnr.json"]
    fn compare_real_sp9_and_reject_wiring_faults() {
        let src = PathBuf::from(std::env::var_os("FPGAFLOW_SCOPE_TANG").unwrap());
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let dir = new_run_dir("sp9_proof").unwrap();
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let read =
            |name| serde_json::from_slice::<Value>(&fs::read(src.join(name)).unwrap()).unwrap();
        let gold = read("synth.json");
        let gate = read("post_pnr.json");
        gowin::reference(gold, "demo", &dir).unwrap();
        let mut names = gate["modules"]["top"]["cells"]
            .as_object()
            .unwrap()
            .iter()
            .filter_map(|(k, c)| (c["type"] == "SP").then_some(k));
        let name = names.next().unwrap();
        assert!(names.next().is_none());
        for pin in [
            "baseline", "AD3", "DI0", "CLK", "BLKSEL0", "WRE", "CE", "DO0",
        ] {
            let mut sample = gate.clone();
            let pins = &mut sample["modules"]["top"]["cells"][name]["connections"];
            if pin == "DO0" {
                let lower = pins["DO0"].take();
                pins["DO0"] = pins["DO1"].take();
                pins["DO1"] = lower;
            } else if pin != "baseline" {
                let forced = if pin == "BLKSEL0" { "OCE" } else { "RESET" };
                assert_ne!(pins[pin], pins[forced]);
                pins[pin] = pins[forced].clone();
            }
            fs::write(dir.join("test.json"), serde_json::to_vec(&sample).unwrap()).unwrap();
            let post = gowin::prepare_netlist(&dir.join("test.json"), &dir, &mut Vec::new(), "")
                .unwrap()
                .unwrap();
            let lib = simulation_models("gowin", "", &post);
            let proof = transition::prove(
                &tc,
                &ctx,
                &dir,
                "demo",
                &lib,
                &post,
                Duration::from_secs(30),
            )
            .ok()
            .unwrap();
            if pin == "baseline" {
                assert!(proof.is_some());
                continue;
            }
            assert!(proof.is_none(), "missed fault on {pin}");
            // Refusing an unsupported configuration or timing out is insufficient.
            let log = fs::read_to_string(dir.join("transition.log")).unwrap();
            assert!(
                log.contains("proof did fail") || log.contains("model found: FAIL"),
                "{pin}: {log}"
            );
            fs::remove_file(dir.join("transition.log")).unwrap();
        }
        fs::remove_dir_all(&dir).unwrap();
    }
}
