// SPDX-License-Identifier: MPL-2.0
//! Two carry lanes can share intermediate logic in one LUT6_2.
//! For S = A xor B, DI = A, a lane emits S xor CI and selects S ? CI : DI.
//! Replacing DI with B is exact. When S is zero the two values agree.
//! Keep one term in the carry site and compute the other outside it. Two
//! external terms with the same inputs can use both outputs of one LUT.
use super::*;

struct Lane<'a> {
    select: &'a Lut,
    data: &'a Lut,
    other: Lut,
}

impl<'a> Lane<'a> {
    fn parse(idx: &Index<'a>, s: Wire, d: Wire) -> Option<Self> {
        let select = idx.circuit.luts.get(&s)?;
        let data = idx.circuit.luts.get(&d)?;
        if select.pins.len() != 4
            || data.pins.len() != 3
            || !idx.local(s, 1)
            || !idx.local(d, 2)
            || data.pins.iter().any(|p| *p == s || select.pins.contains(p))
        {
            return None;
        }
        // Complementary cofactors at the data pin establish the XOR for
        // all 16 addresses, independent of pin order and function polarity.
        let mask = 1usize << select.pins.iter().position(|&p| p == d)?;
        if (0..16).any(|i| ((select.init >> i) ^ (select.init >> (i ^ mask))) & 1 == 0) {
            return None;
        }
        let pins = select.pins.iter().copied().filter(|&p| p != d).collect();
        let other = truth("", pins, |bit| {
            select.eval(|p| if p == d { 0 } else { bit(p) })
        });
        Some(Self {
            select,
            data,
            other,
        })
    }

    fn local_functions(&self, local: &Lut, external: Wire) -> [Lut; 2] {
        let mut pins = local.pins.clone();
        pins.push(external);
        let select = truth(&self.select.name, pins, |bit| {
            local.eval(bit) ^ bit(external)
        });
        let data = Lut {
            name: self.data.name.clone(),
            ..local.clone()
        };
        [select, data]
    }
}

#[derive(Default)]
struct Plan {
    sites: Vec<(String, Value)>,
    functions: Vec<Lut>,
}

fn plan(module: &Value, circuit: &Circuit) -> Option<Plan> {
    // Avoid a second index of a large design without at least two
    // matching LUT widths. Verify topology, fanout and truth tables below.
    let candidates = circuit.lanes.iter().filter(|&&(s, d)| {
        circuit
            .luts
            .get(&s)
            .is_some_and(|lut| lut.pins.len() == 4 && lut.pins.contains(&d))
            && circuit.luts.get(&d).is_some_and(|lut| lut.pins.len() == 3)
    });
    if candidates.take(2).count() != 2 {
        return None;
    }
    let idx = Index::build(module, circuit)?;
    let mut plan = Plan::default();
    let mut wire = idx.highest;
    let mut serial = 0;
    for cell in idx.cells.values() {
        let Some(ports) = carry(cell) else { continue };
        let mut lanes: [Option<Lane>; 4] = std::array::from_fn(|i| {
            Lane::parse(&idx, ports["S"][i].as_u64()?, ports["DI"][i].as_u64()?)
        });
        // Both loads of the new site must lie in one CARRY4. Take disjoint
        // neighboring pairs first, then try the middle if it is still free.
        for (i, j) in [(0, 1), (2, 3), (1, 2)] {
            let (Some(a), Some(b)) = (&lanes[i], &lanes[j]) else {
                continue;
            };
            if !a.data.pins.iter().all(|p| b.other.pins.contains(p)) {
                continue;
            }
            let name = loop {
                let name = format!("$carrypair${}", serial);
                serial += 1;
                if ["", "$LUT5", "$LUT6"]
                    .iter()
                    .all(|suffix| !idx.cells.contains_key(&format!("{name}{suffix}")))
                {
                    break name;
                }
            };
            wire = wire.checked_add(2).filter(|&w| w < i32::MAX as u64)?;
            let cell = json!({"hide_name":1,"attributes":{},"parameters":{}});
            let shared = dual::combine(&cell, a.data, wire - 1, &b.other, wire)?;
            plan.sites.push((name, shared));
            plan.functions.extend(a.local_functions(&a.other, wire - 1));
            plan.functions.extend(b.local_functions(b.data, wire));
            lanes[i] = None;
            lanes[j] = None;
        }
    }
    Some(plan)
}

pub(in crate::engine::artix7::remap) fn pack(module: &mut Value, circuit: &Circuit) -> usize {
    let Some(plan) = plan(module, circuit) else {
        return 0;
    };
    let count = plan.sites.len();
    for lut in plan.functions {
        lut.write(module);
    }
    for (name, cell) in plan.sites {
        module["cells"][name] = cell;
    }
    count
}

#[cfg(test)]
mod tests {
    use super::*;

    fn module() -> Value {
        let mut m = json!({"ports": {}, "netnames": {}, "cells": {"carry": {
            "type":"CARRY4", "hide_name":1, "parameters":{}, "attributes":{},
            "port_directions":{"CI":"input","CYINIT":"input","DI":"input","S":"input","O":"output","CO":"output"},
            "connections":{"S":[15,16,"0","0"],"DI":[13,14,"0","0"],"CI":[11],"CYINIT":["0"],
                "O":[20,21,22,23],"CO":[24,25,26,27]}
        }}});
        // Different pin orders, arbitrary functions and non-terminal D inputs.
        for (out, lut) in [
            (
                13,
                Lut {
                    name: "a".into(),
                    pins: vec![3, 2, 4],
                    init: 0x6b,
                },
            ),
            (
                14,
                Lut {
                    name: "b".into(),
                    pins: vec![8, 9, 10],
                    init: 0x96,
                },
            ),
            (
                15,
                truth("s0", vec![5, 13, 6, 7], |b| b(13) ^ ((b(5) & b(6)) | b(7))),
            ),
            (
                16,
                truth("s1", vec![14, 4, 3, 2], |b| b(14) ^ ((b(4) | b(3)) & b(2))),
            ),
        ] {
            let mut cell = json!({"attributes":{}, "parameters":{}, "hide_name":1});
            lut.write_cell(&mut cell, json!([out]));
            m["cells"][&lut.name] = cell;
        }
        m
    }

    #[test]
    fn shared_site_preserves_both_carry_outputs_for_every_input() {
        let mut m = module();
        m["cells"]["$carrypair$0$LUT5"] = json!({"type":"INV","connections":{"I":[2],"O":[30]},
            "port_directions":{"I":"input","O":"output"}});
        let before = Circuit::parse(&m).unwrap();
        assert_eq!(dual::pack(&mut m, false), Some(1));
        let after = Circuit::parse(&m).unwrap();
        let shared = &m["cells"]["$carrypair$1"];
        assert_eq!(shared["type"], "LUT6_2");
        let pins = &shared["connections"];
        assert_eq!(pins["I5"], json!(["1"]));
        let init = u64::from_str_radix(shared["parameters"]["INIT"].as_str().unwrap(), 2).unwrap();
        for bits in 0..1024u64 {
            let bit = |w: Wire| (bits >> (w - 2)) & 1;
            let address = (0..5).fold(0, |v, i| {
                let pin = &pins[format!("I{i}")][0];
                v | (pin.as_u64().map_or_else(|| u64::from(pin == "1"), bit) << i)
            });
            let read = |w| {
                if pins["O6"][0] == w {
                    (init >> (32 + address)) & 1
                } else if pins["O5"][0] == w {
                    (init >> address) & 1
                } else {
                    bit(w)
                }
            };
            for (d, s) in [(13, 15), (14, 16)] {
                let old_data = before.luts[&d].eval(bit);
                let old_select = before.luts[&s].eval(|p| if p == d { old_data } else { bit(p) });
                let new_data = after.luts[&d].eval(read);
                let new_select = after.luts[&s].eval(read);
                let outputs =
                    |select, data| (select ^ bit(11), if select == 1 { bit(11) } else { data });
                assert_eq!(outputs(old_select, old_data), outputs(new_select, new_data));
            }
        }
    }

    #[test]
    fn declines_visible_shared_constrained_or_unproven_terms() {
        for case in 0..10 {
            let mut m = module();
            match case {
                0 => m["ports"]["tap"] = json!({"bits":[13]}),
                1 => m["netnames"]["probe"] = json!({"bits":[14],"attributes":{},"hide_name":0}),
                2 => m["cells"]["carry"]["attributes"]["KEEP"] = json!("1"),
                3 => m["cells"]["a"]["attributes"]["LOC"] = json!("fixed"),
                4 => m["cells"]["carry"]["connections"]["S"][2] = json!(15),
                5 => m["cells"]["carry"]["connections"]["DI"][2] = json!(14),
                6 => {
                    let table = m["cells"]["s1"]["parameters"]["INIT"].as_str().unwrap();
                    let init = u16::from_str_radix(table, 2).unwrap() ^ 1;
                    m["cells"]["s1"]["parameters"]["INIT"] = json!(format!("{init:016b}"));
                }
                7 => m["cells"]["a"]["connections"]["I0"] = json!([5]),
                8 => {
                    let pins = &mut m["cells"]["carry"]["connections"];
                    for key in ["S", "DI"] {
                        pins[key].as_array_mut().unwrap().swap(1, 3);
                    }
                }
                _ => {
                    m["netnames"]["max"] =
                        json!({"bits":[2147483646],"attributes":{},"hide_name":1})
                }
            }
            let original = m.clone();
            let circuit = Circuit::parse(&m).unwrap();
            assert_eq!(pack(&mut m, &circuit), 0, "case {case}");
            assert_eq!(m, original);
        }
    }
}
