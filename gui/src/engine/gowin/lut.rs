// SPDX-License-Identifier: MPL-2.0
//! Shorten dense XOR networks before Gowin Fast build placement.
//! Keep synth.json as the independent simulation and equivalence reference.
use super::*;
use crate::engine::parity::{self, Lut, Wire};
use serde_json::json;

// synth_gowin runs autoname, so even temporary LUT input buses can
// have public names. Only treat buses from the mapper itself as scratch.
fn generated(item: &Value) -> bool {
    let Some(attrs) = item["attributes"].as_object() else {
        return false;
    };
    attrs
        .keys()
        .all(|k| matches!(k.as_str(), "src" | "force_downto" | "module_not_derived"))
        && item["attributes"]["src"].as_str().is_some_and(|s| {
            !s.contains('|') && s.replace('\\', "/").contains("/gowin/cells_map.v:")
        })
}

fn parse(name: &str, cell: &Value) -> Option<(Wire, Lut)> {
    let ty = cell["type"].as_str()?;
    if !matches!(ty, "LUT1" | "LUT2" | "LUT3" | "LUT4") || !generated(cell) {
        return None;
    }
    let n = usize::from(ty.as_bytes()[3] - b'0');
    let ports = cell["connections"].as_object()?;
    let table = cell["parameters"]["INIT"].as_str()?;
    if ports.len() != n + 1
        || cell["parameters"].as_object()?.len() != 1
        || table.len() != 1 << n
        || !table.bytes().all(|b| matches!(b, b'0' | b'1'))
    {
        return None;
    }
    let bit = |key: &str, dir: &str| {
        let bits = ports.get(key)?.as_array()?;
        if bits.len() != 1 || cell["port_directions"][key] != dir {
            return None;
        }
        bits[0].as_u64()
    };
    let out = bit("F", "output")?;
    let mut pins = Vec::new();
    for i in 0..n {
        let w = bit(&format!("I{i}"), "input")?;
        if w == out || pins.contains(&w) {
            return None;
        }
        pins.push(w);
    }
    Some((
        out,
        Lut {
            name: name.into(),
            pins,
            init: u64::from_str_radix(table, 2).ok()?,
        },
    ))
}

fn level(
    w: Wire,
    luts: &BTreeMap<Wire, Lut>,
    levels: &mut HashMap<Wire, usize>,
    depth: usize,
) -> Option<usize> {
    if depth > 32 {
        return None;
    }
    if let Some(&v) = levels.get(&w) {
        return Some(v);
    }
    let Some(lut) = luts.get(&w) else {
        return Some(0);
    };
    let mut n = 0;
    for &p in &lut.pins {
        n = n.max(level(p, luts, levels, depth + 1)? + 1);
    }
    levels.insert(w, n);
    Some(n)
}

// Input 3 has the shortest maximum LUT delay in the pinned Apicula tables.
// Put deeper signals there. Use fanout to order signals of equal depth.
// Every unused input is a don't-care for both of its possible values.
fn assign(
    cell: &mut Value,
    lut: &Lut,
    levels: &HashMap<Wire, usize>,
    loads: &HashMap<Wire, usize>,
    gw5: bool,
) {
    let n = lut.pins.len();
    let mut order: Vec<_> = (0..n).collect();
    order.sort_by_key(|&i| {
        let p = lut.pins[i];
        (levels.get(&p).copied().unwrap_or(0), loads[&p].min(32))
    });
    if n == 4 && !gw5 {
        order.swap(0, 1);
    }
    let pad = 4 - n;
    let mut init = 0u16;
    for address in 0..16 {
        let original = order
            .iter()
            .enumerate()
            .fold(0usize, |v, (j, &k)| v | (((address >> (j + pad)) & 1) << k));
        init |= (((lut.init >> original) & 1) as u16) << address;
    }
    cell["type"] = json!("LUT4");
    cell["parameters"]["INIT"] = json!(format!("{init:016b}"));
    for i in 0..4 {
        let port = format!("I{i}");
        cell["connections"][&port] = if i < pad {
            json!([])
        } else {
            json!([lut.pins[order[i - pad]]])
        };
        cell["port_directions"][&port] = json!("input");
    }
}

fn rewrite(module: &Value, gw5: bool) -> Option<(Value, usize)> {
    let cells = module["cells"].as_object()?;
    if cells.len() > 16384 {
        return None;
    }
    let mut luts = BTreeMap::new();
    let mut visible = HashSet::new();
    let mut drivers = HashSet::new();
    let mut loads = HashMap::<Wire, usize>::new();
    for port in module["ports"].as_object()?.values() {
        visible.extend(port["bits"].as_array()?.iter().filter_map(Value::as_u64));
    }
    for net in module["netnames"].as_object()?.values() {
        if !generated(net) || net["attributes"].get("force_downto").is_none() {
            visible.extend(net["bits"].as_array()?.iter().filter_map(Value::as_u64));
        }
    }
    for (name, cell) in cells {
        match cell["type"].as_str()? {
            "LUT1" | "LUT2" | "LUT3" | "LUT4" => {
                let (w, lut) = parse(name, cell)?;
                luts.insert(w, lut);
            }
            "IBUF" | "OBUF" | "GND" | "VCC" => {}
            t if t.starts_with("DFF") => {}
            _ => return None,
        }
        for (port, bits) in cell["connections"].as_object()? {
            for w in bits.as_array()?.iter().filter_map(Value::as_u64) {
                match cell["port_directions"][port].as_str()? {
                    "input" => *loads.entry(w).or_default() += 1,
                    "output" if drivers.insert(w) => {}
                    _ => return None,
                }
            }
        }
    }
    // Only discard intermediates whose every load is another parity LUT.
    let plan = parity::rewrite::<4>(
        &luts,
        |w, uses| !visible.contains(&w) && loads.get(&w) == Some(&uses),
        true,
    )?;
    let saved = plan.dead.len();
    for w in plan.dead.keys().chain(plan.plan.keys()) {
        for p in &luts[w].pins {
            *loads.get_mut(p)? -= 1;
        }
    }
    for lut in plan.plan.values() {
        for &p in &lut.pins {
            *loads.entry(p).or_default() += 1;
        }
    }
    for w in plan.dead.keys() {
        luts.remove(w);
    }
    luts.extend(plan.plan);
    let mut levels = HashMap::new();
    for &w in luts.keys() {
        level(w, &luts, &mut levels, 0)?;
    }
    let mut mapped = module.clone();
    let cells = mapped["cells"].as_object_mut()?;
    for name in plan.dead.values() {
        cells.remove(name)?;
    }
    for lut in luts.values() {
        assign(cells.get_mut(&lut.name)?, lut, &levels, &loads, gw5);
    }
    mapped["netnames"].as_object_mut()?.retain(|_, net| {
        !net["bits"].as_array().is_some_and(|bits| {
            bits.iter()
                .filter_map(Value::as_u64)
                .any(|w| plan.dead.contains_key(&w))
        })
    });
    Some((mapped, saved))
}

pub(in crate::engine) fn map(
    netlist: &Value,
    top: &str,
    die: &str,
    path: &Path,
) -> Result<Option<usize>, String> {
    let Some((mapped, saved)) = rewrite(&netlist["modules"][top], die.starts_with("GW5")) else {
        return Ok(None);
    };
    let mut routed = netlist.clone();
    routed["modules"][top] = mapped;
    let data = serde_json::to_vec(&routed).map_err(|e| e.to_string())?;
    fs::write(path, data).map_err(|e| format!("Cannot write Gowin LUT mapping: {e}"))?;
    Ok(Some(saved))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cell(output: Wire, pins: &[Wire], init: u64) -> Value {
        let mut cell = json!({"type":format!("LUT{}",pins.len()),
            "attributes":{"src":"X:\\kit\\share\\yosys\\gowin\\cells_map.v:12"},
            "parameters":{"INIT":format!("{init:0width$b}",width=1<<pins.len())},
            "connections":{"F":[output]},"port_directions":{"F":"output"}});
        for (i, pin) in pins.iter().enumerate() {
            let port = format!("I{i}");
            cell["connections"][&port] = json!([pin]);
            cell["port_directions"][&port] = json!("input");
        }
        cell
    }

    #[test]
    fn pin_assignment_preserves_each_minterm_including_spare_inputs() {
        for n in 1..=4 {
            let pins = &[1, 2, 3, 4][..n];
            for gw5 in [true, false] {
                for term in 0..1u64 << n {
                    let mut cell = cell(100, pins, 1 << term);
                    let (_, lut) = parse("test", &cell).unwrap();
                    assign(
                        &mut cell,
                        &lut,
                        &HashMap::from([(1, 2), (3, 1)]),
                        &HashMap::from([(1, 1), (2, 8), (3, 1), (4, 2)]),
                        gw5,
                    );
                    assert_eq!(cell["connections"]["I3"], json!([1]));
                    assert_eq!(cell["connections"]["F"], json!([100]));
                    let table =
                        u16::from_str_radix(cell["parameters"]["INIT"].as_str().unwrap(), 2)
                            .unwrap();
                    for address in 0..16 {
                        let mut original = 0;
                        for j in 0..4 {
                            if let Some(id) = cell["connections"][format!("I{j}")][0].as_u64() {
                                original |= ((address >> j) & 1) << (id - 1);
                            }
                        }
                        assert_eq!((table >> address) & 1, u16::from(original == term));
                    }
                }
            }
        }
    }

    fn equations() -> Value {
        let mut m = json!({"cells":{},"ports":{},"netnames":{}});
        let mut next = 100;
        for mask in 1..8 {
            let mut signal = 7;
            for p in 0..6 {
                if mask & (1 << (p / 2)) == 0 {
                    continue;
                }
                let name = format!("mix{next}");
                m["cells"][&name] = cell(next, &[signal, p + 1], if signal == 7 { 9 } else { 6 });
                signal = next;
                next += 1;
            }
            m["netnames"][format!("result{mask}")] = json!({"attributes":{},"bits":[signal]});
        }
        m
    }

    fn eval(m: &Value, w: Wire, inputs: u64) -> u64 {
        if w <= 7 {
            return (inputs >> (w - 1)) & 1;
        }
        let c = m["cells"]
            .as_object()
            .unwrap()
            .values()
            .find(|c| c["connections"]["F"][0] == w)
            .unwrap();
        let mut address = 0;
        for j in 0..4 {
            if let Some(w) = c["connections"][format!("I{j}")][0].as_u64() {
                address |= eval(m, w, inputs) << j;
            }
        }
        let table = u64::from_str_radix(c["parameters"]["INIT"].as_str().unwrap(), 2).unwrap();
        (table >> address) & 1
    }

    #[test]
    fn dense_xor_keeps_inversions_and_named_taps() {
        let mut input = equations();
        input["netnames"]["tap"] = json!({"attributes":{"keep":"1"},"bits":[100]});
        let (mapped, saved) = rewrite(&input, false).unwrap();
        assert!(saved > 0);
        assert_eq!(input["netnames"], mapped["netnames"]);
        for net in input["netnames"].as_object().unwrap().values() {
            let w = net["bits"][0].as_u64().unwrap();
            for bits in 0..128 {
                assert_eq!(eval(&input, w, bits), eval(&mapped, w, bits));
            }
        }
    }

    #[test]
    fn skip_constrained_manual_cyclic_or_incomplete_networks() {
        let mut m = equations();
        let original = m["cells"]["mix100"].clone();
        for (attribute, value) in [("keep", "1"), ("BEL", "X1Y1/LUT0"), ("src", "user.v:42")] {
            m["cells"]["mix100"]["attributes"][attribute] = json!(value);
            assert!(rewrite(&m, false).is_none());
            m["cells"]["mix100"] = original.clone();
        }
        m["cells"]["mix100"]["connections"]["I0"] = json!([101]);
        assert!(rewrite(&m, false).is_none());
        m["cells"]["mix100"]["connections"]["I0"] = json!([]);
        assert!(rewrite(&m, false).is_none());
        m["cells"]["mix100"] = original;
        m["cells"]["memory"] = json!({"type":"RAM16SDP4"});
        assert!(rewrite(&m, false).is_none());
    }
}
