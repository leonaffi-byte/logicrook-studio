// SPDX-License-Identifier: MPL-2.0
//! Check the Nexus pseudo-dual-port memories produced by brams_map_nexus.v
//! against nextpnr's OXIDE_EBR packing. Only the verification copies use
//! NX_EBR. The routed design and the configuration sent to the packer stay intact.
use serde_json::{json, Map, Value};
use std::collections::HashSet;

const OUTPUTS: [&str; 2] = ["DOA", "DOB"];

pub(super) fn width(pin: &str) -> Option<usize> {
    match pin {
        "DIA" | "DIB" | "DOA" | "DOB" => Some(18),
        "ADA" | "ADB" => Some(14),
        "CSA" | "CSB" => Some(3),
        "CLKA" | "CLKB" | "CEA" | "CEB" | "WEA" | "WEB" | "RSTA" | "RSTB" => Some(1),
        _ => None,
    }
}

// Yosys stores 32 nine-bit words in each 320-bit hex string, with a zero
// above each word. Do not turn undefined memory contents into zeroes.
fn init(source: &mut Map<String, Value>) -> Option<String> {
    let mut data = String::with_capacity(18432);
    for slot in (0..64).rev() {
        let value = source.remove(&format!("INITVAL_{slot:02X}"))?;
        let value = value.as_str()?;
        // The JSON backend adds a space to strings resembling bit vectors.
        let digits = value
            .strip_suffix(' ')
            .unwrap_or(value)
            .strip_prefix("0x")?;
        if digits.len() != 80 || !digits.bytes().all(|c| c.is_ascii_hexdigit()) {
            return None;
        }
        for pair in digits.as_bytes().chunks_exact(5) {
            let word = u32::from_str_radix(std::str::from_utf8(pair).ok()?, 16).ok()?;
            if word & 0x80200 != 0 {
                return None;
            }
            for n in [word >> 10, word & 511] {
                for bit in (0..9).rev() {
                    data.push(if n & (1 << bit) == 0 { '0' } else { '1' });
                }
            }
        }
    }
    Some(data)
}

fn settings(p: &mut Map<String, Value>, mode: &str) -> Option<Value> {
    if !matches!(mode, "PDPSC16K" | "PDP16K")
        || p.remove("GSR")? != "DISABLED"
        || p.remove("ECC")? != "DISABLED"
        || p.remove("OUTREG")? != "BYPASSED"
    {
        return None;
    }
    let reset = p.remove("RESETMODE")?;
    if !matches!(reset.as_str()?, "SYNC" | "ASYNC") || p.remove("ASYNC_RST_RELEASE")? != reset {
        return None;
    }
    let mut model = json!({"MODE":mode, "INIT_DATA":init(p)?});
    for (logical, side) in [("W", "A"), ("R", "B")] {
        let width = p.remove(&format!("DATA_WIDTH_{logical}"))?;
        if !matches!(width.as_str()?, "X1" | "X2" | "X4" | "X9" | "X18" | "X36") {
            return None;
        }
        let cs = p.remove(&format!("CSDECODE_{logical}"))?;
        if !matches!(cs.as_str()?, "111 " | "111") {
            return None;
        }
        // The bitstream contains the inverted chip select decode.
        model[format!("CSDECODE_{side}")] = json!("000");
        model[format!("WIDTH_{side}")] = width;
        model[format!("RESET_{side}")] = reset.clone();
        model[format!("RELEASE_{side}")] = reset.clone();
    }
    Some(model)
}

fn model(cell: &Value, params: Value, connections: Value) -> Option<Value> {
    let mut ram = cell.clone();
    ram["type"] = json!("NX_EBR");
    ram["parameters"] = params;
    let mut directions = json!({});
    for (pin, bus) in connections.as_object()? {
        let output = OUTPUTS.contains(&pin.as_str());
        let bits = bus.as_array()?;
        if bits.len() != width(pin)?
            || !bits
                .iter()
                .all(|b| b.as_u64().is_some() || (!output && (b == "0" || b == "1")))
        {
            return None;
        }
        directions[pin] = json!(if output { "output" } else { "input" });
    }
    ram["port_directions"] = directions;
    ram["connections"] = connections;
    Some(ram)
}

// Preserve all data bits, including unused upper lanes. Both clocks and
// both resets must still be proved, even on a single-clock primitive.
pub(super) fn source(cell: &Value) -> Option<Value> {
    let mode = cell["type"].as_str()?;
    let mut p = cell["parameters"].as_object()?.clone();
    let params = settings(&mut p, mode)?;
    let mut ports = cell["connections"].as_object()?.clone();
    if !p.is_empty() || cell["port_directions"].as_object()?.len() != ports.len() {
        return None;
    }
    let mut take = |name: &str| {
        let direction = if name == "DO" { "output" } else { "input" };
        if cell["port_directions"][name] != direction {
            return None;
        }
        ports.remove(name)
    };
    let (clka, clkb) = if mode == "PDPSC16K" {
        let clk = take("CLK")?;
        (clk.clone(), clk)
    } else {
        (take("CLKW")?, take("CLKR")?)
    };
    let di = take("DI")?;
    let dout = take("DO")?;
    let di = di.as_array()?;
    let dout = dout.as_array()?;
    if di.len() != 36 || dout.len() != 36 {
        return None;
    }
    let reset = take("RST")?;
    let mut pins = json!({
        "CLKA":clka, "CLKB":clkb, "RSTA":reset, "RSTB":reset,
        "WEA":["1"], "WEB":["0"],
        "DIA":di[..18], "DIB":di[18..], "DOB":dout[..18], "DOA":dout[18..],
    });
    for (a, b) in [
        ("ADA", "ADW"),
        ("ADB", "ADR"),
        ("CSA", "CSW"),
        ("CSB", "CSR"),
        ("CEA", "CEW"),
        ("CEB", "CER"),
    ] {
        pins[a] = take(b)?;
    }
    if !ports.is_empty() {
        return None;
    }
    model(cell, params, pins)
}

fn routed(cell: &Value, wids: &mut HashSet<u32>) -> Option<(Value, usize)> {
    let mut p = cell["parameters"].as_object()?.clone();
    let mode = p.remove("MODE")?;
    let params = settings(&mut p, mode.as_str()?)?;
    // WID locates the initialization record. It is not a data input.
    let id = p.remove("WID")?;
    let id = id.as_str()?;
    let wid = u32::from_str_radix(id, 2).ok()?;
    if id.len() != 32
        || !id.bytes().all(|b| matches!(b, b'0' | b'1'))
        || wid < 2
        || !wids.insert(wid)
    {
        return None;
    }
    let mut ports = cell["connections"].as_object()?.clone();
    let mut dirs = cell["port_directions"].as_object()?.clone();
    let mut pins = json!({});
    let mut tied = 0;
    for name in [
        "DIA", "DIB", "DOA", "DOB", "ADA", "ADB", "CSA", "CSB", "CLKA", "CLKB", "CEA", "CEB",
        "RSTA", "RSTB", "WEA", "WEB", "DWS",
    ] {
        let output = OUTPUTS.contains(&name);
        let n = if name == "DWS" { 5 } else { width(name)? };
        let mut bus = Vec::new();
        for i in 0..n {
            let pin = if n == 1 {
                name.to_owned()
            } else {
                format!("{name}{i}")
            };
            if dirs.remove(&pin)? != if output { "output" } else { "input" } {
                return None;
            }
            let conn = ports.remove(&pin)?;
            let mux = p.remove(&format!("{pin}MUX"));
            let bit = match (conn.as_array()?.as_slice(), mux.as_ref()) {
                ([bit], None) => bit.clone(),
                ([], Some(v)) if !output && matches!(v.as_str()?, "0 " | "1 ") => {
                    tied += 1;
                    json!(v.as_str()?.trim_end())
                }
                _ => return None,
            };
            bus.push(bit);
        }
        if name == "DWS" {
            if !bus.iter().all(|bit| bit == "1") {
                return None;
            }
        } else {
            pins[name] = Value::Array(bus);
        }
    }
    if !ports.is_empty()
        || !dirs.is_empty()
        || !p.is_empty()
        || pins["WEA"] != json!(["1"])
        || pins["WEB"] != json!(["0"])
    {
        return None;
    }
    Some((model(cell, params, pins)?, tied))
}

// Do not substitute a partial bank of models if any record is ambiguous.
pub(super) fn convert(cells: &mut Map<String, Value>) -> Option<usize> {
    let mut wids = HashSet::new();
    let mut converted = Vec::new();
    let mut count = 0;
    for (name, cell) in cells.iter() {
        if cell["type"] == "OXIDE_EBR" {
            let (model, n) = routed(cell, &mut wids)?;
            count += n;
            converted.push((name.clone(), model));
        }
    }
    for (name, cell) in converted {
        cells.insert(name, cell);
    }
    Some(count)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn contents() -> Map<String, Value> {
        (0..64)
            .map(|i| (format!("INITVAL_{i:02X}"), json!(format!("0x{:080x} ", 0))))
            .collect()
    }

    #[test]
    fn initialization_strips_padding_and_preserves_word_order() {
        let mut p = contents();
        p.insert(
            "INITVAL_00".into(),
            json!(format!("0x{:080x}", (257 << 10) + 10)),
        );
        p.insert("INITVAL_01".into(), json!(format!("0x{:080x} ", 511)));
        p.insert(
            "INITVAL_3F".into(),
            json!(format!("0x{:05x}{}", 7 << 10, "0".repeat(75))),
        );
        let data = init(&mut p).unwrap();
        assert!(p.is_empty());
        assert_eq!(data.len(), 18432);
        let word = |index: usize| {
            let end = data.len() - 9 * index;
            u16::from_str_radix(&data[end - 9..end], 2).unwrap()
        };
        assert_eq!(
            [word(0), word(1), word(31), word(32), word(2047)],
            [10, 257, 0, 511, 7]
        );
        for suffix in ["00200", "80000", "0000x", "+0000", "1000"] {
            let mut p = contents();
            p.insert(
                "INITVAL_3F".into(),
                json!(format!("0x{}{suffix}", "0".repeat(75))),
            );
            assert_eq!(init(&mut p), None);
        }
        assert_eq!(init(&mut Map::new()), None);
    }

    #[test]
    fn dual_clock_buses_split_in_opposite_directions() {
        let mut p = json!({
            "ECC":"DISABLED","GSR":"DISABLED","OUTREG":"BYPASSED",
            "RESETMODE":"SYNC","ASYNC_RST_RELEASE":"SYNC",
            "CSDECODE_R":"111 ","CSDECODE_W":"111 ","DATA_WIDTH_W":"X36","DATA_WIDTH_R":"X18"
        });
        p.as_object_mut().unwrap().extend(contents());
        let pins = json!({
            "DI":(20..56).collect::<Vec<_>>(), "DO":(60..96).collect::<Vec<_>>(),
            "ADW":vec!["0";14],"ADR":vec!["0";14],"CLKW":[2],"CLKR":[3],"RST":[4],
            "CEW":[5],"CER":[6],"CSW":["1","1","1"],"CSR":["1","1","1"]
        });
        let mut cell = json!({"type":"PDP16K","connections":pins,"parameters":p});
        for pin in pins.as_object().unwrap().keys() {
            cell["port_directions"][pin] = json!(if pin == "DO" { "output" } else { "input" });
        }
        let normalized = source(&cell).unwrap();
        let bits = &normalized["connections"];
        assert_eq!(bits["CLKA"], json!([2]));
        assert_eq!(bits["CLKB"], json!([3]));
        assert_eq!(bits["DIA"][17], 37);
        assert_eq!(bits["DIB"][0], 38);
        assert_eq!(bits["DOB"][17], 77);
        assert_eq!(bits["DOA"][0], 78);
        for (k, v) in [
            ("OUTREG", "USED"),
            ("ECC", "ENABLED"),
            ("CSDECODE_R", "000 "),
            ("ASYNC_RST_RELEASE", "ASYNC"),
            ("DATA_WIDTH_W", "X8"),
            ("unknown", "0"),
        ] {
            let mut changed = cell.clone();
            changed["parameters"][k] = json!(v);
            assert!(source(&changed).is_none(), "{k}");
        }
        cell["connections"]["DI"][0] = json!("x");
        assert!(source(&cell).is_none());
    }

    #[test]
    #[ignore = "requires the native Nexus database, synthesis, routing and verification tools"]
    fn uart_memory_proof_rejects_changed_contents_and_clock() {
        use super::super::*;
        use crate::core::{read_devices, EXIT_OK};
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let req = BuildRequest {
            force_rebuild: true,
            root: root.into(),
            wsl_distro: None,
            design_dir: Some(root.join("designs/uart_lifcl")),
            custom_files: vec![],
            device: "LIFCL-40-9BG400C".into(),
            package: "CABGA400".into(),
            top: "uart".into(),
            freq: 100.0,
            objective: Default::default(),
            effort: "default".into(),
            seeds: 1,
            route_top: None,
            sim: "auto".into(),
            auto_pins: false,
            allow_unconstrained: false,
            no_check: false,
            no_formal: false,
            scope: None, ..Default::default()
        };
        let (tx, rx) = mpsc::channel();
        run_native_build(
            &tc,
            &read_devices(root),
            req,
            tx.clone(),
            || {},
            Arc::default(),
            Arc::default(),
        );
        let (code, report) = rx
            .try_iter()
            .find_map(|e| match e {
                BuildEvent::Done(code, report) => Some((code, report.unwrap())),
                _ => None,
            })
            .unwrap();
        assert_eq!(code, EXIT_OK, "{report:?}");
        assert_eq!(report.check_state, "pass");
        assert!(
            report.formal_line.contains("4 matching hard blocks"),
            "{}",
            report.formal_line
        );
        let dir = &report.out_dir;
        let mut packed = read_netlist(&dir.join("post_pnr.json")).unwrap();
        let cells = packed["modules"]
            .as_object_mut()
            .unwrap()
            .values_mut()
            .next()
            .unwrap()["cells"]
            .as_object_mut()
            .unwrap();
        let mut bank: Map<String, Value> = cells
            .iter()
            .filter(|(_, c)| c["type"] == "OXIDE_EBR")
            .map(|(k, c)| (k.clone(), c.clone()))
            .collect();
        assert_eq!(bank.len(), 4);
        let keys: Vec<_> = bank.keys().cloned().collect();
        let wid = bank[&keys[0]]["parameters"]["WID"].clone();
        for (param, changed) in [
            ("WID", wid),
            ("WEAMUX", json!("0 ")),
            ("DWS0MUX", json!("0 ")),
            ("CLKBMUX", json!("INV")),
        ] {
            let mut bad = bank.clone();
            bad[&keys[1]]["parameters"][param] = changed;
            let orig = bad.clone();
            assert!(convert(&mut bad).is_none(), "{param}");
            assert_eq!(bad, orig, "partial conversion");
        }
        assert!(convert(&mut bank).unwrap() > 0);
        let mut gate = read_netlist(&dir.join("post_route.json")).unwrap();
        let module = gate["modules"]
            .as_object()
            .unwrap()
            .keys()
            .next()
            .unwrap()
            .clone();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let lib = simulation_models("nexus", "lifcl", "")
            .replace("io_stubs.v", "-DFPGAFLOW_FORMAL io_stubs.v");
        let check = |g: &Value| {
            transition::prove(
                &tc,
                &ctx,
                dir,
                "uart",
                &lib,
                &g.to_string(),
                Duration::from_secs(20),
            )
            .ok()
            .unwrap()
        };
        let mut altered = gate.clone();
        let data = &mut altered["modules"][&module]["cells"][&keys[0]]["parameters"]["INIT_DATA"];
        let mut bits = data.as_str().unwrap().to_string();
        bits.replace_range(..1, if bits.starts_with('0') { "1" } else { "0" });
        *data = json!(bits);
        assert!(check(&altered).is_none());
        gate["modules"][&module]["cells"][&keys[0]]["connections"]["CLKB"] = json!(["0"]);
        assert!(check(&gate).is_none());
        let log = fs::read_to_string(dir.join("transition.log")).unwrap();
        assert!(log.contains("proof did fail") || log.contains("model found: FAIL"));
    }
}
