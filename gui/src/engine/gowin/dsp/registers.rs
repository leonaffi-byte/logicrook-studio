// SPDX-License-Identifier: MPL-2.0
//! Pack a complete bank of synchronous registers into a standalone multiplier.
//! The reference remains the original synthesis JSON. The routed model below
//! reconstructs registers solely from the packed product's own ports.
use super::{constants, json, Map, Value};
use std::collections::{HashMap, HashSet};
use std::path::Path;

fn bit(cell: &Value, port: &str) -> Option<u64> {
    let [v] = cell["connections"][port].as_array()?.as_slice() else {
        return None;
    };
    v.as_u64()
}

fn ordinary(item: &Value) -> bool {
    item["attributes"].as_object().is_some_and(|a| {
        a.keys()
            .all(|k| matches!(k.as_str(), "src" | "module_not_derived" | "force_downto"))
    })
}

fn wires(item: &Value) -> impl Iterator<Item = u64> + '_ {
    item.as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_u64)
}

#[derive(Default)]
struct Connections {
    loads: HashMap<u64, usize>,
    protected: HashSet<u64>,
    max: u64,
}

impl Connections {
    fn scan(module: &Value) -> Option<Self> {
        let mut info = Self::default();
        for (section, ports) in [("ports", true), ("netnames", false)] {
            for item in module[section].as_object()?.values() {
                for id in wires(&item["bits"]) {
                    info.max = info.max.max(id);
                    if ports || !ordinary(item) {
                        info.protected.insert(id);
                    }
                    if ports && item["direction"] != "input" {
                        *info.loads.entry(id).or_default() += 1;
                    }
                }
            }
        }
        for cell in module["cells"].as_object()?.values() {
            for (pin, bus) in cell["connections"].as_object()? {
                for id in wires(bus) {
                    info.max = info.max.max(id);
                    if cell["port_directions"][pin] != "output" {
                        *info.loads.entry(id).or_default() += 1;
                    }
                }
            }
        }
        Some(info)
    }
}

struct Bank<'a> {
    clk: u64,
    reset: Option<u64>,
    outputs: Vec<(usize, u64, &'a str, u64)>,
}

fn parameters(gw5: bool) -> Value {
    if gw5 {
        json!({"C_SEL":"0","OREG_CLK":"CLK0","OREG_CE":"CE0","OREG_RESET":"RESET0","MULT_RESET_MODE":"SYNC"})
    } else {
        json!({"OUT_REG":"1","MULT_RESET_MODE":"SYNC"})
    }
}

fn candidate<'a>(
    c: &Value,
    info: &Connections,
    flops: &HashMap<u64, (&'a str, &Value)>,
    constant: impl Fn(&Value) -> Option<bool>,
) -> Option<Bank<'a>> {
    let gw5 = c["type"] == "MULTALU27X18";
    if !ordinary(c) || super::unpack(c, super::width(c)?, false, &constant).is_none() {
        return None;
    }
    let plain = json!({"D":"input","Q":"output","CLK":"input"});
    let mut directions = json!({"D":"input","Q":"output","CLK":"input","RESET":"input"});
    if gw5 {
        directions["CE"] = json!("input");
    }
    let mut controls = None;
    let mut outputs = Vec::new();
    for (i, id) in wires(&c["connections"]["DOUT"]).enumerate() {
        if info.protected.contains(&id) {
            return None;
        }
        match info.loads.get(&id) {
            None => continue,
            Some(1) => {}
            _ => return None,
        }
        let &(name, ff) = flops.get(&id)?;
        let (clk, q) = (bit(ff, "CLK")?, bit(ff, "Q")?);
        let (reset, expected) = match (gw5, ff["type"].as_str()?) {
            (false, "DFF") => (None, &plain),
            (false, "DFFR") | (true, "DFFRE") => (Some(bit(ff, "RESET")?), &directions),
            _ => return None,
        };
        if !ordinary(ff)
            || ff["parameters"] != json!({})
            || ff["connections"].as_object()?.len() != expected.as_object()?.len()
            || &ff["port_directions"] != expected
            || (gw5 && constant(&json!(bit(ff, "CE")?)) != Some(true))
            || info.protected.contains(&q)
            || constant(&json!(clk)).is_some()
            || reset.is_some_and(|id| constant(&json!(id)).is_some())
            || *controls.get_or_insert((clk, reset)) != (clk, reset)
        {
            return None;
        }
        outputs.push((i, id, name, q));
    }
    let (clk, reset) = controls?;
    Some(Bank {
        clk,
        reset,
        outputs,
    })
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(in crate::engine) enum OutputMode {
    Mult18,
    Mult9And18,
    Gw5,
}

impl OutputMode {
    fn supports(self, c: &Value) -> bool {
        matches!(
            (self, super::width(c)),
            (Self::Mult9And18, Some(9 | 18)) | (Self::Mult18, Some(18)) | (Self::Gw5, Some(27))
        )
    }
}

pub(in crate::engine) fn map_outputs(
    design: &Value,
    top: &str,
    dest: &Path,
    mode: OutputMode,
) -> Result<Option<(usize, usize, &'static str)>, String> {
    let module = &design["modules"][top];
    let cells = module["cells"]
        .as_object()
        .ok_or("Missing synthesis cells")?;
    let gw5 = mode == OutputMode::Gw5;
    let flops: HashMap<_, _> = cells
        .iter()
        .filter(|(_, c)| matches!(c["type"].as_str(), Some("DFF" | "DFFR" | "DFFRE")))
        .filter_map(|(name, c)| Some((bit(c, "D")?, (name.as_str(), c))))
        .collect();
    // Some unsigned designs contain only GND. nextpnr turns a Yosys
    // constant into the same physical VCC net during packing.
    let vcc = match cells.values().find(|c| c["type"] == "VCC") {
        Some(cell) => json!(bit(cell, "V")),
        None if !gw5 => json!("1"),
        None => return Ok(None),
    };
    let constant = constants(cells);
    if flops.is_empty() || constant(&vcc) != Some(true) {
        return Ok(None);
    }
    let Some(info) = Connections::scan(module) else {
        return Ok(None);
    };
    let mut mapped = None;
    let mut removed = HashSet::new();
    let mut count = 0;
    let mut narrow = 0;
    for (name, c) in cells.iter().filter(|(_, c)| mode.supports(c)) {
        let Some(bank) = candidate(c, &info, &flops, constant) else {
            continue;
        };
        let copy = mapped.get_or_insert_with(|| design.clone());
        let cells = copy["modules"][top]["cells"].as_object_mut().unwrap();
        let product = &mut cells[name];
        product["parameters"] = parameters(gw5);
        let pins = &mut product["connections"];
        // All three primitives use the first control input. GW5A has a second,
        // unused set that the decoder requires to remain tied low.
        pins["CLK"][0] = json!(bank.clk);
        // The combinational core decoder already checked that RESET is
        // tied low. Leave that connection intact for banks without reset.
        if let Some(reset) = bank.reset {
            pins["RESET"][0] = json!(reset);
        }
        if c["type"] == "MULT9X9" {
            narrow += 1;
        }
        pins["CE"][0] = vcc.clone();
        for &(i, _, _, q) in &bank.outputs {
            pins["DOUT"][i] = json!(q);
        }
        for (_, id, ff, _) in bank.outputs {
            removed.insert(id);
            cells.remove(ff);
        }
        count += 1;
    }
    let Some(mut mapped) = mapped else {
        return Ok(None);
    };
    mapped["modules"][top]["netnames"]
        .as_object_mut()
        .unwrap()
        .retain(|_, net| !wires(&net["bits"]).any(|id| removed.contains(&id)));
    let bytes = serde_json::to_vec(&mapped).map_err(|e| e.to_string())?;
    std::fs::write(dest, bytes).map_err(|e| format!("Cannot write Gowin placement input: {e}"))?;
    let kind = if gw5 {
        "MULTALU27X18"
    } else if narrow == 0 {
        "MULT18X18"
    } else if narrow == count {
        "MULT9X9"
    } else {
        "MULT9X9 and MULT18X18"
    };
    Ok(Some((count, removed.len(), kind)))
}

fn registered(c: &Value) -> bool {
    (matches!(super::width(c), Some(9 | 18)) && c["parameters"]["OUT_REG"] == "1")
        || (c["type"] == "MULTALU27X18" && c["parameters"].get("OREG_CLK").is_some())
}

pub(super) fn expand(module: &mut Value) -> Result<(), String> {
    let cells = module["cells"].as_object().ok_or("Missing routed cells")?;
    if !cells.values().any(registered) {
        return Ok(());
    }
    let info = Connections::scan(module).ok_or("Malformed registered product netlist")?;
    let mut next = info.max;
    let constant = constants(cells);
    let cells = module["cells"].as_object_mut().unwrap();
    let mut added = Map::new();
    for (name, c) in cells.iter_mut() {
        if !registered(c) {
            continue;
        }
        let invalid = || format!("Unsupported registered multiplier configuration on {name}");
        let gw5 = c["type"] == "MULTALU27X18";
        let controls = if gw5 {
            ["CLK0", "CE0", "RESET0"]
        } else {
            ["CLK", "CE", "RESET"]
        };
        let clk = bit(c, controls[0]).ok_or_else(invalid)?;
        let ce = bit(c, controls[1]).ok_or_else(invalid)?;
        let reset = bit(c, controls[2]).ok_or_else(invalid)?;
        let reset_const = constant(&json!(reset));
        if c["parameters"] != parameters(gw5)
            || constant(&json!(clk)).is_some()
            || reset_const == Some(true)
            || (gw5 && reset_const.is_some())
            || constant(&json!(ce)) != Some(true)
            || controls.iter().any(|&p| {
                c["port_directions"][p] != "input"
                    || (!gw5
                        && !c["attributes"][p]
                            .as_str()
                            .and_then(|v| u32::from_str_radix(v, 2).ok())
                            .is_some_and(|v| v < 4))
            })
        {
            return Err(invalid());
        }
        let outputs = if gw5 {
            48
        } else {
            2 * super::width(c).ok_or_else(invalid)?
        };
        for i in 0..outputs {
            let port = format!("DOUT{i}");
            let q = bit(c, &port).ok_or_else(invalid)?;
            if !info.loads.contains_key(&q) {
                continue;
            }
            next = next
                .checked_add(1)
                .filter(|&id| id <= i32::MAX as u64)
                .ok_or_else(invalid)?;
            let key = format!("$fpgaflow$oreg_{name}_{i}");
            let mut ff = json!({
                "hide_name":1, "type":"DFFR", "parameters":{}, "attributes":{},
                "port_directions":{"D":"input","Q":"output","CLK":"input","RESET":"input"},
                "connections":{"D":[next],"Q":[q],"CLK":[clk],"RESET":[reset]}
            });
            if reset_const == Some(false) {
                ff["type"] = json!("DFF");
                ff["port_directions"]
                    .as_object_mut()
                    .unwrap()
                    .remove("RESET");
                ff["connections"].as_object_mut().unwrap().remove("RESET");
            }
            if gw5 {
                ff["type"] = json!("DFFRE");
                ff["port_directions"]["CE"] = json!("input");
                ff["connections"]["CE"] = json!([ce]);
            }
            added.insert(key, ff);
            c["connections"][&port] = json!([next]);
        }
        // The remaining combinational core still goes through the full pin decoder.
        c["parameters"] = if gw5 { json!({"C_SEL":"0"}) } else { json!({}) };
        for pin in controls {
            c["connections"][pin] = json!(["0"]);
        }
    }
    for (name, ff) in added {
        if cells.insert(name, ff).is_some() {
            return Err("Gowin register name collision".into());
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn circuit() -> Value {
        let mut pins = json!({"CLK":["0"],"RESET":["0"],"CE":["0"],"ASIGN":["1"],"BSIGN":["1"],
            "ASEL":["0"],"BSEL":["0"]});
        pins["A"] = json!(vec![10; 18]);
        pins["B"] = json!(vec![11; 18]);
        for key in ["SIA", "SIB"] {
            pins[key] = json!(vec!["0"; 18]);
        }
        pins["DOUT"] = json!((30..66).collect::<Vec<_>>());
        let mut dirs = json!({});
        for k in pins.as_object().unwrap().keys() {
            dirs[k] = json!(if k == "DOUT" { "output" } else { "input" });
        }
        let mut module = json!({"ports":{},"netnames":{},"cells":{
            "mult":{"type":"MULT18X18","connections":pins,"port_directions":dirs,"parameters":{},"attributes":{}},
            "one":{"type":"VCC","connections":{"V":[2]},"port_directions":{"V":"output"}}
        }});
        for (name, d, q) in [("ff0", 30, 70), ("ff1", 31, 71)] {
            module["cells"][name] = json!({"type":"DFFR","attributes":{},"parameters":{},
                "connections":{"D":[d],"Q":[q],"CLK":[3],"RESET":[4]},
                "port_directions":{"D":"input","Q":"output","CLK":"input","RESET":"input"}});
        }
        module
    }

    fn eligible(m: &Value) -> bool {
        let cells = m["cells"].as_object().unwrap();
        let ff = cells
            .iter()
            .filter(|(_, c)| matches!(c["type"].as_str(), Some("DFF" | "DFFR" | "DFFRE")))
            .filter_map(|(name, c)| Some((bit(c, "D")?, (name.as_str(), c))))
            .collect();
        candidate(
            &cells["mult"],
            &Connections::scan(m).unwrap(),
            &ff,
            constants(cells),
        )
        .is_some()
    }

    fn small_circuit() -> Value {
        let mut m = circuit();
        let product = &mut m["cells"]["mult"];
        product["type"] = json!("MULT9X9");
        for key in ["A", "B", "SIA", "SIB", "DOUT"] {
            product["connections"][key]
                .as_array_mut()
                .unwrap()
                .truncate(if key == "DOUT" { 18 } else { 9 });
        }
        m["cells"]["ff1"]["connections"]["D"] = json!([47]);
        m
    }

    #[test]
    fn small_banks_require_router_support_and_uniform_reset() {
        let mut m = small_circuit();
        let product = &m["cells"]["mult"];
        assert!(!OutputMode::Mult18.supports(product));
        assert!(!OutputMode::Gw5.supports(product));
        assert!(OutputMode::Mult9And18.supports(product));
        assert!(eligible(&m));
        for name in ["ff0", "ff1"] {
            let ff = &mut m["cells"][name];
            ff["type"] = json!("DFF");
            for section in ["connections", "port_directions"] {
                ff[section].as_object_mut().unwrap().remove("RESET");
            }
            assert_eq!(eligible(&m), name == "ff1");
        }
        m["cells"]["ff1"]["connections"]["CLK"] = json!([2]);
        assert!(!eligible(&m));
    }

    fn gw5a_circuit() -> Value {
        let mut m = circuit();
        m["cells"]["mult"] = super::super::tests::gw5a_product();
        for (name, d) in [("ff0", 100), ("ff1", 147)] {
            let ff = &mut m["cells"][name];
            ff["type"] = json!("DFFRE");
            ff["port_directions"]["CE"] = json!("input");
            ff["connections"]["CE"] = json!([2]);
            ff["connections"]["D"] = json!([d]);
        }
        m
    }

    #[test]
    fn gw5a_requires_a_complete_bank_with_permanent_enable() {
        let m = gw5a_circuit();
        assert!(eligible(&m));
        for (path, value) in [
            ("/cells/ff1/connections/CE", json!([5])),
            ("/cells/ff0/connections/CE", json!([])),
            ("/cells/ff0/connections/RESET", json!([8])),
            ("/cells/ff0/connections/CLK", json!([8])),
            ("/cells/ff0/port_directions/CE", json!("output")),
            ("/cells/ff0/attributes", json!({"keep":1})),
            ("/ports", json!({"raw":{"direction":"output","bits":[147]}})),
            ("/cells/mult/connections/A/3", json!(100)),
            ("/cells/mult/connections/CLK/1", json!(3)),
            (
                "/cells/mult/parameters",
                json!({"C_SEL":"0","AREG_CLK":"CLK1"}),
            ),
        ] {
            let mut altered = m.clone();
            *altered.pointer_mut(path).unwrap() = value;
            assert!(!eligible(&altered), "{path}");
        }
    }

    #[test]
    fn gw5a_decodes_both_halves_from_the_actual_routed_controls() {
        let mut m = gw5a_circuit();
        let c = &mut m["cells"]["mult"];
        c["parameters"] = parameters(true);
        for key in [
            "A", "B", "DOUT", "C", "D", "SIA", "CASI", "CLK", "CE", "RESET", "ADDSUB",
        ] {
            let bus = c["connections"]
                .as_object_mut()
                .unwrap()
                .remove(key)
                .unwrap();
            let dir = c["port_directions"]
                .as_object_mut()
                .unwrap()
                .remove(key)
                .unwrap();
            if !matches!(key, "SIA" | "CASI") {
                for (i, b) in bus.as_array().unwrap().iter().enumerate() {
                    let p = format!("{key}{i}");
                    c["connections"][&p] = json!([b]);
                    c["port_directions"][&p] = dir.clone();
                }
            }
        }
        for (key, id) in [("CLK0", 8), ("RESET0", 9), ("CE0", 2)] {
            c["connections"][key] = json!([id]);
        }
        for (path, value) in [
            ("/connections/CE0", json!([9])),
            ("/connections/CLK1", json!([8])),
            ("/connections/RESET0", json!([2])),
            ("/connections/C0", json!(["1"])),
            ("/port_directions/CLK0", json!("output")),
            ("/parameters/MULT_RESET_MODE", json!("ASYNC")),
            ("/parameters/OREG_RESET", json!("RESET1")),
            ("/parameters/OREG_CLK", json!("CLK1")),
            ("/parameters/OREG_CE", json!("CE1")),
            ("/attributes", json!({"USE_CASCADE_OUT":1})),
        ] {
            let mut altered = m.clone();
            *altered["cells"]["mult"].pointer_mut(path).unwrap() = value;
            assert!(
                super::super::products(&mut altered, true).is_err(),
                "{path}"
            );
        }
        super::super::products(&mut m, true).unwrap();
        let core = &m["cells"]["mult"];
        assert_eq!(core["type"], "$mul");
        for i in [0, 47] {
            let ff = &m["cells"][format!("$fpgaflow$oreg_mult_{i}")];
            assert_eq!(ff["type"], "DFFRE");
            let pins = &ff["connections"];
            assert_eq!(pins["D"][0], core["connections"]["Y"][i]);
            assert_eq!(pins["Q"][0], 100 + i);
            assert_eq!(pins["CLK"], json!([8]));
            assert_eq!(pins["RESET"], json!([9]));
            assert_eq!(pins["CE"], json!([2]));
        }
    }

    #[test]
    fn all_used_outputs_must_be_exclusive_and_compatible() {
        let mut m = circuit();
        assert!(eligible(&m));
        assert_eq!(super::super::profile(&m, "GW1N-9C"), Some((1, true)));
        for (path, value) in [
            ("/cells/ff1/connections/RESET", json!([9])),
            ("/cells/ff0/connections/CLK", json!([9])),
            ("/cells/ff1/parameters", json!({"INIT":"1"})),
            ("/cells/ff0/type", json!("DFFRE")),
            ("/cells/ff0/attributes", json!({"keep":1})),
            ("/ports", json!({"raw":{"direction":"output","bits":[30]}})),
            (
                "/netnames",
                json!({"q":{"bits":[70],"attributes":{"init":"1"}}}),
            ),
            ("/cells/mult/connections/A/1", json!(31)),
            ("/cells/mult/connections/B/0", json!(32)),
        ] {
            let mut altered = m.clone();
            *altered.pointer_mut(path).unwrap() = value;
            assert!(!eligible(&altered), "{path}");
        }
        m["cells"]["mult"]["parameters"] = json!({"PIPE_REG":"1"});
        assert_eq!(super::super::profile(&m, "GW1N-9C"), Some((1, false)));
    }

    #[test]
    fn proof_uses_the_routed_clock_and_reset_and_rejects_unknown_modes() {
        check_routed_output(circuit(), false);
        check_routed_output(small_circuit(), true);
    }

    fn check_routed_output(mut m: Value, small: bool) {
        if small {
            m["cells"]["zero"] = json!({"type":"GOWIN_GND","connections":{"G":[9]},"port_directions":{"G":"output"}});
        }
        let c = &mut m["cells"]["mult"];
        c["parameters"] = json!({"OUT_REG":"1","MULT_RESET_MODE":"SYNC"});
        for (key, id) in [("CLK", 8), ("RESET", 9), ("CE", 2)] {
            c["connections"][key] = json!([id]);
            c["attributes"][key] = json!("00");
        }
        for key in ["A", "B", "DOUT", "SIA", "SIB"] {
            let bus = c["connections"]
                .as_object_mut()
                .unwrap()
                .remove(key)
                .unwrap();
            let dir = c["port_directions"]
                .as_object_mut()
                .unwrap()
                .remove(key)
                .unwrap();
            if !key.starts_with("SI") {
                for (i, b) in bus.as_array().unwrap().iter().enumerate() {
                    let p = format!("{key}{i}");
                    c["connections"][&p] = json!([b]);
                    c["port_directions"][&p] = dir.clone();
                }
            }
        }
        for (path, value) in [
            ("/connections/CE", json!([3])),
            ("/connections/RESET", json!([2])),
            ("/parameters/MULT_RESET_MODE", json!("ASYNC")),
            (
                "/parameters",
                json!({"OUT_REG":"1","MULT_RESET_MODE":"SYNC","AREG":"1"}),
            ),
            ("/attributes/CLK", json!("101")),
        ] {
            let mut altered = m.clone();
            *altered["cells"]["mult"].pointer_mut(path).unwrap() = value;
            assert!(
                super::super::products(&mut altered, true).is_err(),
                "{path}"
            );
        }
        super::super::products(&mut m, true).unwrap();
        let core = &m["cells"]["mult"];
        assert_eq!(core["type"], "$mul");
        for i in [0, if small { 17 } else { 1 }] {
            let ff = &m["cells"][format!("$fpgaflow$oreg_mult_{i}")];
            let q = &ff["connections"];
            assert_eq!(q["D"][0], core["connections"]["Y"][i]);
            assert_eq!(q["Q"][0], 30 + i);
            assert_eq!(q["CLK"], json!([8]));
            if small {
                assert_eq!(ff["type"], "DFF");
                assert!(q.get("RESET").is_none());
                assert!(ff["port_directions"].get("RESET").is_none());
            } else {
                assert_eq!(ff["type"], "DFFR");
                assert_eq!(q["RESET"], json!([9]));
            }
        }
    }
}
