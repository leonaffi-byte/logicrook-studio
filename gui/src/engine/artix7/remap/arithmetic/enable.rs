// SPDX-License-Identifier: MPL-2.0
//! Extract shared clock enables from banks of feedback multiplexers.
//! Each five-input LUT becomes a LUT3. Two lanes then fit one LUT6_2.
use super::*;

// Allow for a new enable LUT and slice control set.
const MIN_BANK: usize = 8;

// Fast build gets only one placement attempt per seed. Limit this rewrite
// to wide banks and give each copy of the enable a bounded local load.
const FAST_BANK: usize = 128;

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
struct Control {
    select: Wire,
    update: Wire,
    hold: u64,
}

impl Control {
    fn active(&self, bit: &dyn Fn(Wire) -> u64) -> bool {
        bit(self.select) + 2 * bit(self.update) != self.hold
    }
}

// Force the discarded control away from its hold value to obtain a
// candidate. Check every input combination, including both values of Q.
fn extract(lut: &Lut, q: Wire, circuit: &Circuit, minimum: usize) -> Option<(Control, Lut)> {
    if lut.pins.len() != 5 || !lut.pins.contains(&q) {
        return None;
    }
    let controls: Vec<_> = lut
        .pins
        .iter()
        .copied()
        .filter(|&p| p != q && circuit.fanout(p) >= minimum)
        .collect();
    for &select in &controls {
        for &update in &controls {
            if select == update {
                continue;
            }
            let pins: Vec<_> = lut
                .pins
                .iter()
                .copied()
                .filter(|&p| p != q && p != update)
                .collect();
            for hold in 0..4 {
                let ctrl = Control {
                    select,
                    update,
                    hold,
                };
                let data = truth(&lut.name, pins.clone(), |bit| {
                    lut.eval(|p| {
                        if p == q {
                            0
                        } else if p == update {
                            1 - (hold >> 1)
                        } else {
                            bit(p)
                        }
                    })
                });
                let rebuilt = truth("", lut.pins.clone(), |bit| {
                    if ctrl.active(bit) {
                        data.eval(bit)
                    } else {
                        bit(q)
                    }
                });
                if rebuilt.init == lut.init {
                    return Some((ctrl, data));
                }
            }
        }
    }
    None
}

type BankKey = (Control, Wire, String, String);

fn lane(idx: &Index, ff: &Value, minimum: usize) -> Option<(BankKey, Lut)> {
    let ty = ff["type"].as_str()?;
    let reset = match ty {
        "FDRE" => "R",
        "FDSE" => "S",
        "FDCE" => "CLR",
        "FDPE" => "PRE",
        _ => return None,
    };
    if !primitive(ff, 5)
        || ff["parameters"].as_object()?.keys().any(|k| k != "INIT")
        || ff["connections"]["CE"] != json!(["1"])
        || ff["port_directions"]["Q"] != "output"
        || ["D", "C", "CE", reset]
            .iter()
            .any(|p| ff["port_directions"][*p] != "input")
    {
        return None;
    }
    let d = bit(ff, "D")?;
    let q = bit(ff, "Q")?;
    let clock = bit(ff, "C")?;
    let [clear] = ff["connections"][reset].as_array()?.as_slice() else {
        return None;
    };
    if !idx.local(d, 1) || idx.protected.contains(&q) {
        return None;
    }
    let lut = idx.circuit.luts.get(&d)?;
    let (control, data) = extract(lut, q, idx.circuit, minimum)?;
    Some(((control, clock, ty.into(), clear.to_string()), data))
}

struct Bank {
    name: String,
    enable: Value,
    wire: Wire,
    lanes: Vec<(String, Lut)>,
}

fn plan(module: &Value, circuit: &Circuit, fast: bool) -> Option<Vec<Bank>> {
    let minimum = if fast { FAST_BANK } else { MIN_BANK };
    if circuit
        .luts
        .values()
        .filter(|lut| lut.pins.len() == 5)
        .take(minimum)
        .count()
        < minimum
    {
        return None;
    }
    let idx = Index::build(module, circuit)?;
    let mut groups: BTreeMap<BankKey, Vec<(String, Lut)>> = BTreeMap::new();
    for (name, ff) in idx.cells {
        if let Some((key, data)) = lane(&idx, ff, minimum) {
            groups.entry(key).or_default().push((name.clone(), data));
        }
    }
    let mut banks = Vec::new();
    let mut wire = idx.highest;
    for ((control, ..), lanes) in groups {
        if lanes.len() < minimum {
            continue;
        }
        // Limit the width to avoid a tiny tail. For example, 129 registers get
        // groups of 65 and 64 instead of a lone control set on the tail.
        let copies = if fast {
            lanes.len().div_ceil(FAST_BANK)
        } else {
            1
        };
        let width = lanes.len().div_ceil(copies);
        let mut lanes = lanes.into_iter();
        while !lanes.as_slice().is_empty() {
            wire = wire.checked_add(1).filter(|&w| w < i32::MAX as u64)?;
            let name = format!("$fpgaflow$enable_{wire}");
            if idx.cells.contains_key(&name)
                || module["netnames"].get(&name).is_some()
                || module["ports"].get(&name).is_some()
            {
                // A collision must never leave a partially split bank.
                if fast {
                    return None;
                }
                break;
            }
            let lut = truth(&name, vec![control.select, control.update], |bit| {
                u64::from(control.active(bit))
            });
            let mut enable = json!({"hide_name":1,"attributes":{},"parameters":{}});
            lut.write_cell(&mut enable, json!([wire]));
            banks.push(Bank {
                name,
                enable,
                wire,
                lanes: lanes.by_ref().take(width).collect(),
            });
        }
    }
    Some(banks)
}

pub(in crate::engine::artix7::remap) fn pack(module: &mut Value) -> usize {
    let Some(circuit) = Circuit::parse(module) else {
        return 0;
    };
    apply(module, &circuit, false).0
}

pub(in crate::engine::artix7::remap) fn apply(
    module: &mut Value,
    circuit: &Circuit,
    fast: bool,
) -> (usize, HashSet<Wire>) {
    let Some(banks) = plan(module, circuit, fast) else {
        return Default::default();
    };
    let mut count = 0;
    let mut enables = HashSet::new();
    for bank in banks {
        enables.insert(bank.wire);
        module["cells"][&bank.name] = bank.enable;
        for (ff, data) in bank.lanes {
            data.write(module);
            module["cells"][&ff]["connections"]["CE"] = json!([bank.wire]);
            count += 1;
        }
    }
    (count, enables)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bank(hold: u64, ty: &str, reset: &str) -> Value {
        bank_width(hold, ty, reset, 8)
    }

    fn bank_width(hold: u64, ty: &str, reset: &str, count: u64) -> Value {
        let mut m = json!({"ports":{}, "netnames":{}, "cells":{}});
        let step = count.max(100);
        for i in 0..count {
            let (d, q, a, b) = (step + i, 2 * step + i, 3 * step + i, 4 * step + i);
            let mut pins = vec![q, 4, a, b, 3];
            pins.rotate_left((i % 5) as usize);
            let lut = truth("mux", pins, |get| {
                if get(3) != hold & 1 {
                    get(b)
                } else if get(4) != hold >> 1 {
                    get(a)
                } else {
                    get(q)
                }
            });
            let mut cell = json!({"attributes":{},"hide_name":1,"parameters":{}});
            lut.write_cell(&mut cell, json!([d]));
            m["cells"][format!("mux{i}")] = cell;
            m["cells"][format!("reg{i}")] = json!({
                "type":ty,"attributes":{}, "parameters":{"INIT":"1"}, "hide_name":1,
                "port_directions":{"C":"input","CE":"input","D":"input","Q":"output",(reset):"input"},
                "connections":{"C":[5],"CE":["1"],"D":[d],"Q":[q],(reset):[6]}
            });
        }
        m
    }

    #[test]
    fn feedback_matches_every_address_and_shares_one_enable() {
        for (ty, reset) in [
            ("FDRE", "R"),
            ("FDCE", "CLR"),
            ("FDSE", "S"),
            ("FDPE", "PRE"),
        ] {
            for hold in 0..4 {
                let mut m = bank(hold, ty, reset);
                m["netnames"]["unused"] = json!({"bits":[905],"attributes":{}});
                let before = Circuit::parse(&m).unwrap();
                let original = m.clone();
                assert_eq!(pack(&mut m), 8);
                let after = Circuit::parse(&m).unwrap();
                assert_eq!(after.luts.len(), 9);
                let ce = &after.luts[&906];
                assert_eq!(ce.pins.len(), 2);
                for i in 0..8u64 {
                    let ff = format!("reg{i}");
                    let mut expected = original["cells"][&ff].clone();
                    expected["connections"]["CE"] = json!([906]);
                    assert_eq!(m["cells"][&ff], expected);
                    let d = 100 + i;
                    let old = &before.luts[&d];
                    let new = &after.luts[&d];
                    assert_eq!(new.pins.len(), 3);
                    for addr in 0..32u64 {
                        let get = |w| (addr >> old.pins.iter().position(|&p| p == w).unwrap()) & 1;
                        let next = if ce.eval(get) == 1 {
                            new.eval(get)
                        } else {
                            get(200 + i)
                        };
                        assert_eq!(next, old.eval(get));
                    }
                }
                assert_eq!(pack(&mut m), 0);
                assert_eq!(dual::pack(&mut m, false), Some(4));
            }
        }
    }

    #[test]
    fn fast_build_limits_fanout_and_keeps_enable_luts_separate() {
        for (size, expected) in [
            (128, vec![128]),
            (129, vec![64, 65]),
            (257, vec![85, 86, 86]),
        ] {
            let mut m = bank_width(1, "FDRE", "R", size);
            let mut area = m.clone();
            let (pairs, registers, copies) = dual::pack_fast(&mut m, false).unwrap();
            assert_eq!((registers, copies), (size as usize, expected.len()));
            assert_eq!(pairs, size as usize / 2);
            let circuit = Circuit::parse(&m).unwrap();
            let mut loads = Vec::new();
            for (&wire, lut) in &circuit.luts {
                if lut.name.starts_with("$fpgaflow$enable_") {
                    assert_eq!(lut.pins.len(), 2);
                    loads.push(circuit.fanout(wire));
                }
            }
            loads.sort_unstable();
            assert_eq!(loads, expected);
            assert_eq!(pack(&mut area), size as usize);
            assert_eq!(Circuit::parse(&area).unwrap().luts.len(), size as usize + 1);
        }
    }

    #[test]
    fn fast_build_skips_small_or_incomplete_banks_atomically() {
        for case in 0..4 {
            let size = [127, 128, 129, 129][case];
            let mut m = bank_width(0, "FDRE", "R", size);
            match case {
                0 => (),
                1 => m["cells"]["reg0"]["connections"]["R"] = json!([7]),
                // Only the second copy would collide or run out of identifiers.
                2 => m["netnames"]["$fpgaflow$enable_646"] = json!({"bits":[6],"attributes":{}}),
                _ => m["netnames"]["unused"] = json!({"bits":[2147483645],"attributes":{}}),
            }
            let original = m.clone();
            assert_eq!(dual::pack_fast(&mut m, false), Some((0, 0, 0)));
            assert_eq!(m, original);
        }
    }

    #[test]
    fn rejects_incomplete_banks_and_protected_logic() {
        for case in 0..16 {
            let mut m = bank(0, "FDRE", "R");
            let reg = &mut m["cells"]["reg0"];
            match case {
                0 => reg["connections"]["C"] = json!([60]),
                1 => reg["connections"]["R"] = json!(["0"]),
                2 => reg["connections"]["CE"] = json!([4]),
                3 => reg["parameters"]["IS_D_INVERTED"] = json!("1"),
                4 => reg["attributes"]["keep"] = json!("1"),
                5 => reg["hide_name"] = json!(0),
                6 => reg["connections"]["Q"] = json!([60]),
                7 => m["cells"]["reg1"]["connections"]["D"] = json!([100]),
                8 => m["cells"]["mux0"]["attributes"]["DONT_TOUCH"] = json!("1"),
                9 => m["netnames"]["visible"] = json!({"bits":[100],"attributes":{},"hide_name":0}),
                10 => m["ports"]["probe"] = json!({"bits":[100]}),
                11 => m["netnames"]["q"] = json!({"bits":[200],"attributes":{"keep":1}}),
                12 => m["netnames"]["unused"] = json!({"bits":[2147483646],"attributes":{}}),
                13 => m["netnames"]["$fpgaflow$enable_408"] = json!({"bits":[6],"attributes":{}}),
                14 => {
                    let init = &mut m["cells"]["mux0"]["parameters"]["INIT"];
                    let old = u32::from_str_radix(init.as_str().unwrap(), 2).unwrap();
                    *init = json!(format!("{:032b}", old ^ 1));
                }
                _ => reg["type"] = json!("CUSTOM"),
            }
            let before = m.clone();
            assert_eq!(pack(&mut m), 0, "case {case}");
            assert_eq!(m, before);
        }
    }
}
