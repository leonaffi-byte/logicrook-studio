// SPDX-License-Identifier: MPL-2.0
use super::*;

fn increment(width: usize) -> Value {
    let mut m = json!({"cells":{},"ports":{},"netnames":{}});
    let cells = &mut m["cells"];
    cells["inv"] = json!({"type":"INV","hide_name":1,"parameters":{},"attributes":{},
        "port_directions":{"I":"input","O":"output"},"connections":{"I":[100],"O":[90]}});
    for src in (0..width).step_by(4) {
        let mut select = vec![];
        for i in src..src + 4 {
            select.push(if i == 0 {
                json!(90)
            } else if i < width {
                json!(100 + i)
            } else {
                json!("0")
            });
            if i < width {
                let d = if i == 0 { 90 } else { 500 + i };
                cells[format!("ff{i}")] = json!({"type":"FDRE","hide_name":1,"parameters":{"INIT":"0"},"attributes":{},
                    "port_directions":{"D":"input","Q":"output","C":"input","CE":"input","R":"input"},
                    "connections":{"D":[d],"Q":[100+i],"CE":["1"],"C":[2],"R":[3]}});
            }
        }
        let ci = if src == 0 {
            json!("0")
        } else {
            json!(900 + src - 1)
        };
        let di = if src == 0 { "1" } else { "0" };
        let sum = 500 + src;
        let co = 900 + src;
        cells[format!("c{src}")] = json!({"type":"CARRY4","hide_name":1,"parameters":{},"attributes":{},
           "port_directions":{"CI":"input","CYINIT":"input","DI":"input","S":"input","O":"output","CO":"output"},
           "connections":{"S":select,"DI":[di,"0","0","0"],"CI":[ci],"CYINIT":["0"],
             "O":[sum,sum+1,sum+2,sum+3],"CO":[co,co+1,co+2,co+3]}});
    }
    m
}

// Evaluate the generated LUT pins directly in emission order, independently
// of the shared mapping code. Exercise every state of a 16-bit machine.
fn check_states(width: usize, states: impl Iterator<Item = u128>) {
    let m = increment(width);
    let circuit = Circuit::parse(&m).unwrap();
    let plan = plan(&m, &circuit, true).unwrap();
    let mut pins = vec![false; plan.builder.wire as usize + 3];
    pins[1] = true;
    let mut programs = vec![];
    let id = |x: &Value| x.as_u64().unwrap_or_else(|| u64::from(x == "1")) as usize;
    for (_, cell) in &plan.builder.cells {
        let p = &cell["connections"];
        let init = u64::from_str_radix(cell["parameters"]["INIT"].as_str().unwrap(), 2).unwrap();
        for (port, n) in [("O", 6), ("O5", 5), ("O6", 6)] {
            if p.get(port).is_none() {
                continue;
            }
            let inputs = (0..n)
                .filter_map(|i| p.get(format!("I{i}")).map(|v| id(&v[0])))
                .collect::<Vec<_>>();
            programs.push((init, inputs, id(&p[port][0])));
        }
    }
    let mut mapped = m.clone();
    assert_eq!(plan.apply(&mut mapped), (1, 0));
    let controls = (0..width)
        .map(|i| {
            let c = &mapped["cells"][format!("ff{i}")]["connections"];
            (id(&c["D"][0]), id(&c["CE"][0]))
        })
        .collect::<Vec<_>>();
    for state in states {
        for i in 0..width {
            pins[100 + i] = state >> i & 1 != 0;
        }
        for (init, ins, output) in &programs {
            let addr = ins
                .iter()
                .enumerate()
                .map(|(i, &w)| (pins[w] as usize) << i)
                .sum::<usize>();
            pins[*output] = init >> addr & 1 != 0;
        }
        for (i, &(d, ce)) in controls.iter().enumerate() {
            let q = if pins[ce] { pins[d] } else { pins[100 + i] };
            assert_eq!(
                q,
                state.wrapping_add(1) >> i & 1 != 0,
                "width {width}, bit {i}, state {state}"
            );
        }
    }
}

#[test]
fn counter_preserves_all_states_and_partial_groups() {
    check_states(16, 0..65536);
    for width in [
        17, 19, 20, 21, 24, 25, 26, 29, 30, 31, 32, 33, 35, 36, 37, 63, 64, 127,
    ] {
        check_states(
            width,
            (0..=width).flat_map(|i| [(1u128 << i) - 1, 1 << i, !(1 << i)]),
        );
    }
}

#[test]
fn counter_enables_share_sites_without_chaining() {
    let m = increment(32);
    let rewrite = plan(&m, &Circuit::parse(&m).unwrap(), false).unwrap();
    let builder = &rewrite.builder;
    assert_eq!(builder.cells.len(), 22);
    assert_eq!(rewrite.pairs(), 21);
    let enables: HashSet<_> = builder.enables.iter().map(|(_, w)| *w).collect();
    assert_eq!(enables.len(), 6);
    for (_, cell) in &builder.cells {
        for i in 0..6 {
            if let Some(pin) = cell["connections"][format!("I{i}")][0].as_u64() {
                // The first group propagate also enables the second group.
                assert!(pin == builder.enables[0].1 || !enables.contains(&pin));
            }
        }
    }
}

#[test]
fn area_trials_may_group_short_chains_and_avoid_packer_aliases() {
    for width in [12, 16, 27, 28, 32] {
        let mut m = increment(width);
        m["cells"]["$fastinc$0$LUT5"] =
            json!({"type":"OBUF","port_directions":{"I":"input"},"connections":{"I":[100]}});
        let c = Circuit::parse(&m).unwrap();
        assert_eq!(plan(&m, &c, false).is_some(), width >= 28);
        let alt = plan(&m, &c, true);
        assert_eq!(alt.is_some(), width >= 16);
        if let Some(rewrite) = alt {
            assert!(rewrite.pairs() > 0);
            rewrite.apply(&mut m);
            assert!(m["cells"].get("$fastinc$0").is_none());
            assert!(m["cells"].get("$fastinc$1").is_some());
        }
    }
}

#[test]
fn decline_observable_intermediates_and_unsupported_registers() {
    for case in 0..10 {
        let mut m = increment(20);
        match case {
            0 => m["ports"]["tap"] = json!({"bits":[506]}),
            1 => m["netnames"]["named"] = json!({"hide_name":0,"attributes":{},"bits":[907]}),
            2 => m["cells"]["ff11"]["connections"]["CE"] = json!([4]),
            3 => m["cells"]["ff4"]["parameters"]["IS_D_INVERTED"] = json!("1"),
            4 => m["cells"]["c8"]["connections"]["DI"][2] = json!("1"),
            5 => m["cells"]["c12"]["attributes"]["keep"] = json!("1"),
            6 => m["cells"]["ff4"]["connections"]["C"] = json!([7]),
            7 => {
                m["cells"]["tap"] =
                    json!({"type":"OBUF","port_directions":{"I":"input"},"connections":{"I":[506]}})
            }
            8 => m["cells"]["c4"]["connections"]["CYINIT"] = json!(["1"]),
            _ => m["cells"]["extra"] = m["cells"]["ff15"].clone(),
        }
        assert!(
            plan(
                &m,
                &Circuit::parse(&m).unwrap_or_else(|| panic!("invalid fixture {case}")),
                true
            )
            .is_none(),
            "case {case}"
        );
    }
}

#[test]
fn compare_reduction_preserves_every_mux_choice() {
    let mut m = increment(4);
    for (key, output, init) in [("s", 41, 0b1100), ("d", 42, 0b1010)] {
        let lut = Lut {
            name: key.into(),
            pins: vec![11, 12],
            init,
        };
        let mut cell = json!({"hide_name":1,"parameters":{},"attributes":{}});
        lut.write_cell(&mut cell, json!([output]));
        m["cells"][key] = cell;
    }
    let p = &mut m["cells"]["c0"]["connections"];
    p["S"] = json!([41, 13, 14, "0"]);
    p["DI"] = json!([42, 15, 16, "0"]);
    for i in 0..3 {
        m["cells"]
            .as_object_mut()
            .unwrap()
            .remove(&format!("ff{i}"));
    }
    let mut live = m.clone();
    live["ports"]["tap"] = json!({"bits":[901]});
    assert!(plan(&live, &Circuit::parse(&live).unwrap(), false).is_none());
    let result = plan(&m, &Circuit::parse(&m).unwrap(), false).unwrap();
    assert_eq!(result.apply(&mut m), (0, 1));
    let (_, first) = Lut::parse("d", &m["cells"]["d"]).unwrap();
    let (out, last) = Lut::parse("c0", &m["cells"]["c0"]).unwrap();
    assert_eq!(out, 503);
    for i in 0..64u64 {
        let input = |w: Wire| i >> (w - 11) & 1;
        let mut ci = 0;
        for (s, d) in [(12, 11), (13, 15), (14, 16)] {
            if input(s) == 0 {
                ci = input(d);
            }
        }
        let a = first.eval(input);
        assert_eq!(last.eval(|w| if w == 42 { a } else { input(w) }), ci);
    }
}
