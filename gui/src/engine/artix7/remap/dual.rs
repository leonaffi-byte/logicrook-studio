// SPDX-License-Identifier: MPL-2.0
//! Try two independent LUT outputs per physical site in the area search.
//! A tied-high I5 selects the upper 32 INIT bits for O6. O5 always reads
//! the low 32 bits. Both halves must use exactly the same input ordering.
use super::*;
use std::cmp::Reverse;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(in crate::engine) enum Pairing {
    Dual,
    Xor,
    Enables,
}

pub(in crate::engine) fn pair_luts(
    source: &Path,
    top: &str,
    output: &Path,
    pairing: Pairing,
) -> Result<usize, String> {
    let mut design = read_netlist(source)?;
    let module = &mut design["modules"][top];
    // Factor the untouched synthesis netlist, whose original temporary
    // wires give the new parity terms unique names and identifiers.
    let factor_xor = pairing == Pairing::Xor;
    if factor_xor {
        let Some(plan) = Circuit::parse(module).and_then(|c| c.parity(true)) else {
            return Ok(0);
        };
        plan.apply(module);
    }
    let mut groups = 0;
    if matches!(enabled(), Ok(true)) {
        if let Some(plan) = Circuit::parse(module).and_then(|c| arithmetic::plan(module, &c, true))
        {
            groups = plan.pairs();
            plan.apply(module);
        }
    }
    // Only pay for another placement when a bank actually changed.
    if pairing == Pairing::Enables && arithmetic::enable::pack(module) == 0 {
        return Ok(0);
    }
    let Some(pairs) = pack(module, factor_xor) else {
        return Ok(0);
    };
    let count = groups + pairs;
    if count > 0 {
        let bytes = serde_json::to_vec(&design).map_err(|e| e.to_string())?;
        fs::write(output, bytes).map_err(|e| e.to_string())?;
    }
    Ok(count)
}

#[derive(Default)]
struct Graph {
    parents: HashMap<Wire, Vec<Wire>>,
    levels: HashMap<Wire, Option<usize>>,
    restricted: HashSet<Wire>,
    registered: HashSet<Wire>,
}

impl Graph {
    fn index(module: &Value) -> Option<Self> {
        let mut graph = Self::default();
        for cell in module["cells"].as_object()?.values() {
            let ty = cell["type"].as_str()?;
            let register = matches!(ty, "FDRE" | "FDSE" | "FDCE" | "FDPE");
            let ordinary = matches!(
                ty,
                "LUT1" | "LUT2" | "LUT3" | "LUT4" | "LUT5" | "LUT6" | "INV" | "OBUF"
            );
            let mut inputs = vec![];
            let mut outputs = vec![];
            for (name, connection) in cell["connections"].as_object()? {
                let wires = connection.as_array()?.iter().filter_map(Value::as_u64);
                match cell["port_directions"][name].as_str()? {
                    "input" => {
                        if register && name == "D" {
                            graph.registered.extend(wires.clone());
                        } else if !ordinary && !(register && name == "CE") {
                            // Keep carry, wide mux and other dedicated connections free.
                            graph.restricted.extend(wires.clone());
                        }
                        if !register {
                            inputs.extend(wires);
                        }
                    }
                    "output" => outputs.extend(wires),
                    _ => return None,
                }
            }
            if inputs.len().saturating_mul(outputs.len()) > 65536 {
                return None;
            }
            for w in outputs {
                if graph.parents.insert(w, inputs.clone()).is_some() {
                    return None;
                }
            }
        }
        Some(graph)
    }

    // Treat all the inputs of a combinational cell as dependencies. Pair
    // only within a level, so that even a pin unused by one truth table
    // cannot introduce a loop through the other half. Skip deep or cyclic cones.
    fn level(&mut self, w: Wire, depth: usize) -> Option<usize> {
        if let Some(level) = self.levels.get(&w) {
            return *level;
        }
        if depth >= 128 {
            return None;
        }
        self.levels.insert(w, None);
        let mut level = 0;
        if let Some(parents) = self.parents.remove(&w) {
            level = 1;
            for parent in parents {
                level = level.max(1 + self.level(parent, depth + 1)?);
            }
        }
        self.levels.insert(w, Some(level));
        Some(level)
    }
}

pub(super) fn pack(module: &mut Value, group_sinks: bool) -> Option<usize> {
    pair(module, group_sinks, Circuit::parse(module)?, HashSet::new())
}

pub(super) fn pack_fast(module: &mut Value, group_sinks: bool) -> Option<(usize, usize, usize)> {
    let mut circuit = Circuit::parse(module)?;
    let (registers, enables) = arithmetic::enable::apply(module, &circuit, true);
    let copies = enables.len();
    if copies > 0 {
        circuit = Circuit::parse(module)?;
    }
    let pairs = pair(module, group_sinks, circuit, enables)?;
    Some((pairs, registers, copies))
}

fn pair(
    module: &mut Value,
    group_sinks: bool,
    circuit: Circuit,
    enables: HashSet<Wire>,
) -> Option<usize> {
    let mut graph = Graph::index(module)?;
    // Each replica needs to be free to move near its own registers.
    graph.restricted.extend(enables);
    let mut levels = BTreeMap::<usize, Vec<Wire>>::new();
    for (&w, lut) in &circuit.luts {
        if lut.pins.len() > 5 || circuit.fanout(w) == 0 || graph.restricted.contains(&w) {
            continue;
        }
        if let Some(level) = graph.level(w, 0) {
            // A sole load on a register D pin ends the combinational
            // path. Two such sinks cannot depend on one another even at
            // different depths. Keep intermediates in their original levels.
            let terminal = group_sinks && graph.registered.contains(&w) && circuit.fanout(w) == 1;
            levels
                .entry(if terminal { usize::MAX } else { level })
                .or_default()
                .push(w);
        }
    }
    let cells = module["cells"].as_object_mut()?;
    let mut count = 0;
    for wires in levels.values() {
        // Bound both memory and comparisons for wide datapaths. Within
        // each window prioritize shared inputs, then full sites and low fanout.
        // Dense shared equations can connect distant outputs. Examine
        // all pairs within each bounded block for this extra candidate.
        let (block, window) = if group_sinks { (512, 512) } else { (1024, 96) };
        for group in wires.chunks(block) {
            let mut choices = vec![];
            for (i, &x) in group.iter().enumerate() {
                let a = &circuit.luts[&x].pins;
                for &y in group[i + 1..].iter().take(window) {
                    let b = &circuit.luts[&y].pins;
                    let common = a.iter().filter(|p| b.contains(p)).count();
                    let width = a.len() + b.len() - common;
                    if width <= 5 {
                        choices.push((
                            Reverse(common),
                            Reverse(width),
                            circuit.fanout(x) + circuit.fanout(y),
                            x,
                            y,
                        ));
                    }
                }
            }
            choices.sort_unstable();
            let mut used = HashSet::new();
            for (_, _, _, mut x, mut y) in choices {
                if used.contains(&x) || used.contains(&y) {
                    continue;
                }
                // O6 has a direct connection to the primary flip-flop.
                let registered = |w| graph.registered.contains(&w) && circuit.fanout(w) == 1;
                if registered(y) && !registered(x) {
                    std::mem::swap(&mut x, &mut y);
                }
                let hi = &circuit.luts[&x];
                let lo = &circuit.luts[&y];
                // nextpnr creates two cells with these suffixes at pack time.
                if ["$LUT5", "$LUT6"]
                    .iter()
                    .any(|suffix| cells.contains_key(&format!("{}{suffix}", hi.name)))
                {
                    continue;
                }
                let dual = combine(&cells[&hi.name], hi, x, lo, y)?;
                cells.insert(hi.name.clone(), dual);
                cells.remove(&lo.name);
                used.extend([x, y]);
                count += 1;
            }
        }
    }
    // The ordinary pass excluded every carry S and DI driver. Their
    // original functions and load counts in circuit are still valid.
    Some(count + arithmetic::shared::pack(module, &circuit))
}

pub(super) fn combine(cell: &Value, hi: &Lut, x: Wire, lo: &Lut, y: Wire) -> Option<Value> {
    let mut pins = hi.pins.clone();
    pins.extend_from_slice(&lo.pins);
    pins.sort_unstable();
    pins.dedup();
    if pins.len() > 5 || pins.contains(&x) || pins.contains(&y) || x == y {
        return None;
    }
    let mut init = 0;
    for i in 0..32u64 {
        let bit = |p| (i >> pins.binary_search(&p).unwrap()) & 1;
        init |= lo.eval(bit) << i;
        init |= hi.eval(bit) << (32 + i);
    }
    let mut output = cell.clone();
    output["type"] = json!("LUT6_2");
    output["parameters"]["INIT"] = json!(format!("{init:064b}"));
    output["connections"] = json!({"O6":[x],"O5":[y],"I5":["1"]});
    output["port_directions"] = json!({"O6":"output","O5":"output","I5":"input"});
    for index in 0..5 {
        let key = format!("I{index}");
        output["connections"][&key] = pins
            .get(index)
            .map_or_else(|| json!(["0"]), |pin| json!([pin]));
        output["port_directions"][&key] = json!("input");
    }
    Some(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn design() -> Value {
        let mut design = json!({"cells": {}, "ports": {}, "netnames": {}});
        for (name, output, pins, init) in [
            ("a", 11, vec![4, 3, 2], 0x72),
            ("b", 12, vec![5, 2, 1], 0xb6),
        ] {
            design["cells"][name] = json!({"hide_name":1, "attributes":{}, "parameters":{}, "connections":{"O":[output]}});
            Lut {
                name: name.into(),
                pins,
                init,
            }
            .write(&mut design);
            design["cells"][format!("ff{name}")] = json!({"type":"FDRE","port_directions":{"D":"input","Q":"output"},"connections":{"D":[output],"Q":[output+20]}});
        }
        design
    }

    #[test]
    fn different_levels_may_share_only_at_single_register_sinks() {
        for extra_load in [false, true] {
            let mut m = design();
            m["cells"]["inv"] = json!({"type":"INV","connections":{"I":[8],"O":[5]},"port_directions":{"I":"input","O":"output"}});
            if extra_load {
                m["cells"]["extra"] = json!({"type":"OBUF","connections":{"I":[11],"O":[18]},"port_directions":{"I":"input","O":"output"}});
            }
            assert_eq!(pack(&mut m, false), Some(0));
            assert_eq!(pack(&mut m, true), Some(usize::from(!extra_load)));
        }
    }

    #[test]
    fn both_outputs_match_all_addresses_with_permuted_pins() {
        let mut m = design();
        assert_eq!(pack(&mut m, false), Some(1));
        let pair = &m["cells"]["a"];
        assert!(m["cells"].get("b").is_none());
        assert_eq!(pair["type"], "LUT6_2");
        let ports = &pair["connections"];
        assert_eq!(ports["I5"], json!(["1"]));
        assert_eq!(ports["O5"], json!([12]));
        assert_eq!(ports["O6"], json!([11]));
        for i in 0..5 {
            assert_eq!(ports[format!("I{i}")], json!([i + 1]));
        }
        let table = u64::from_str_radix(pair["parameters"]["INIT"].as_str().unwrap(), 2).unwrap();
        for i in 0..32 {
            let hi = ((i >> 3) & 1) | ((i >> 1) & 2) | ((i << 1) & 4);
            let lo = (i >> 4) | (i & 2) | ((i & 1) << 2);
            assert_eq!((table >> (i + 32)) & 1, (0x72 >> hi) & 1);
            assert_eq!((table >> i) & 1, (0xb6 >> lo) & 1);
        }
    }

    #[test]
    fn reject_kept_wires_excess_width_dedicated_loads_and_indirect_dependencies() {
        for case in 0..6 {
            let mut m = design();
            match case {
                0 => m["netnames"]["keep"] = json!({"attributes":{"keep":1},"bits":[11]}),
                1 => m["cells"]["b"]["connections"]["I1"] = json!([8]),
                2 => m["cells"]["ffb"]["type"] = json!("MUXF7"),
                3 => {
                    m["cells"]["inv"] = json!({"type":"INV","connections":{"I":[11],"O":[5]},"port_directions":{"I":"input","O":"output"}});
                }
                4 => m["cells"]["a"]["connections"]["I0"] = json!([11]),
                _ => m["cells"]["ffb"]["type"] = json!("RAM32M"),
            }
            let before = m.clone();
            assert_eq!(pack(&mut m, false), Some(0), "case {case}");
            assert_eq!(m, before);
        }
    }

    #[test]
    fn short_inputs_are_padded_and_the_direct_register_gets_o6() {
        let mut m = design();
        m["cells"]["ffa"]["type"] = json!("OBUF");
        m["cells"]["b"]["connections"]["I0"] = json!([3]);
        assert_eq!(pack(&mut m, false), Some(1));
        let ports = &m["cells"]["b"]["connections"];
        assert_eq!(ports["O6"], json!([12]));
        assert_eq!(ports["I4"], json!(["0"]));
    }
}
