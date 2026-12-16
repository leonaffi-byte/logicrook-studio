// SPDX-License-Identifier: MPL-2.0
//! Exact, local rewrites of the Yosys LUT graph before OpenXC7 packing.
//! Keep synth.json intact for simulation, equivalence, and synthesis reuse.
use super::*;
use serde_json::json;
use std::collections::{BTreeMap, HashMap, HashSet};

mod arithmetic;
mod dual;
use crate::engine::parity::{self, Lut, Wire};
pub(in crate::engine) use dual::{pair_luts, Pairing};
impl parity::Rewrite {
    fn apply(self, module: &mut Value) -> usize {
        for lut in self.plan.values() {
            lut.write(module);
        }
        let cells = module["cells"].as_object_mut().unwrap();
        for name in self.dead.values() {
            cells.remove(name);
        }
        module["netnames"]
            .as_object_mut()
            .unwrap()
            .retain(|_, net| {
                !net["bits"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .filter_map(Value::as_u64)
                    .any(|w| self.dead.contains_key(&w))
            });
        self.dead.len()
    }
}

impl Lut {
    fn parse(name: &str, cell: &Value) -> Option<(Wire, Self)> {
        let n = match cell["type"].as_str()? {
            ty @ ("LUT1" | "LUT2" | "LUT3" | "LUT4" | "LUT5" | "LUT6") => {
                (ty.as_bytes()[3] - b'0') as usize
            }
            _ => return None,
        };
        let ports = cell["connections"].as_object()?;
        let table = cell["parameters"]["INIT"].as_str()?;
        if ports.len() != n + 1
            || cell["parameters"].as_object()?.len() != 1
            || !safe_attributes(cell)
            || table.len() != 1 << n
            || !table.bytes().all(|v| matches!(v, b'0' | b'1'))
        {
            return None;
        }
        let wire = |p: &str, dir: &str| {
            let conn = ports.get(p)?.as_array()?;
            if conn.len() != 1 || cell["port_directions"][p] != dir {
                return None;
            }
            conn[0].as_u64()
        };
        let out = wire("O", "output")?;
        let mut pins = Vec::with_capacity(n);
        for i in 0..n {
            let pin = wire(&format!("I{i}"), "input")?;
            if pin == out || pins.contains(&pin) {
                return None;
            }
            pins.push(pin);
        }
        Some((
            out,
            Self {
                name: name.into(),
                pins,
                init: u64::from_str_radix(table, 2).ok()?,
            },
        ))
    }

    fn write(&self, module: &mut Value) {
        let cell = &mut module["cells"][&self.name];
        let output = cell["connections"]["O"].take();
        self.write_cell(cell, output);
    }

    fn write_cell(&self, cell: &mut Value, output: Value) {
        cell["connections"] = json!({"O":output});
        cell["port_directions"] = json!({"O":"output"});
        for (i, &wire) in self.pins.iter().enumerate() {
            let p = format!("I{i}");
            cell["connections"][&p] = json!([wire]);
            cell["port_directions"][&p] = json!("input");
        }
        let n = self.pins.len();
        cell["type"] = json!(format!("LUT{n}"));
        cell["parameters"]["INIT"] = json!(format!("{:0width$b}", self.init, width = 1 << n));
    }

    fn eval(&self, input: impl Fn(Wire) -> u64) -> u64 {
        (self.init >> address(&self.pins, input)) & 1
    }
}

fn address(pins: &[Wire], bit: impl Fn(Wire) -> u64) -> u64 {
    pins.iter().enumerate().map(|(i, &w)| bit(w) << i).sum()
}

// Treat unfamiliar metadata conservatively, including KEEP, DONT_TOUCH,
// fixed locations, probe wires and user-instantiated primitives.
fn safe_attributes(object: &Value) -> bool {
    object["attributes"].as_object().is_some_and(|a| {
        a.keys().all(|k| {
            matches!(
                k.as_str(),
                "module_not_derived" | "src" | "force_downto" | "hdlname"
            )
        })
    })
}

#[derive(Default)]
struct Circuit {
    luts: BTreeMap<Wire, Lut>,
    loads: HashMap<Wire, usize>,
    visible: HashSet<Wire>,
    lanes: Vec<(Wire, Wire)>,
}

impl Circuit {
    fn parse(module: &Value) -> Option<Self> {
        let mut result = Self::default();
        let mut driven = HashSet::new();
        let mut locked = HashSet::new();
        for port in module["ports"].as_object()?.values() {
            locked.extend(port["bits"].as_array()?.iter().filter_map(Value::as_u64));
        }
        for net in module["netnames"].as_object()?.values() {
            let wires = net["bits"].as_array()?.iter().filter_map(Value::as_u64);
            if !safe_attributes(net) {
                locked.extend(wires.clone());
            }
            if net["hide_name"] != 1 {
                result.visible.extend(wires);
            }
        }
        for (name, cell) in module["cells"].as_object()? {
            let ports = cell["connections"].as_object()?;
            for (port, bits) in ports {
                for wire in bits.as_array()?.iter().filter_map(Value::as_u64) {
                    match cell["port_directions"][port].as_str()? {
                        "input" => *result.loads.entry(wire).or_default() += 1,
                        "output" if driven.insert(wire) => {}
                        _ => {
                            locked.insert(wire);
                        }
                    }
                }
            }
            if cell["hide_name"] == 1 {
                if let Some((out, lut)) = Lut::parse(name, cell) {
                    result.luts.insert(out, lut);
                }
            }
            if cell["type"] == "CARRY4" && safe_attributes(cell) {
                let s = ports.get("S")?.as_array()?;
                let di = ports.get("DI")?.as_array()?;
                if s.len() == 4 && di.len() == 4 {
                    result.lanes.extend(
                        s.iter()
                            .zip(di)
                            .filter_map(|(s, d)| s.as_u64().zip(d.as_u64())),
                    );
                }
            }
        }
        result.luts.retain(|k, _| !locked.contains(k));
        Some(result)
    }

    fn parity(&self, dense: bool) -> Option<parity::Rewrite> {
        parity::rewrite::<6>(
            &self.luts,
            |w, uses| !self.visible.contains(&w) && uses == self.fanout(w),
            dense,
        )
    }

    fn fanout(&self, wire: Wire) -> usize {
        self.loads.get(&wire).copied().unwrap_or(0)
    }

    fn carry(&self, mut apply: impl FnMut(&Lut)) -> (usize, usize) {
        let (mut composed, mut factored) = (0, 0);
        let mut changed = HashSet::new();
        for &(s, d) in &self.lanes {
            let (Some(sum), Some(data)) = (self.luts.get(&s), self.luts.get(&d)) else {
                continue;
            };
            if s == d || changed.contains(&s) || data.pins.contains(&s) {
                continue;
            }
            let replacement = if self.fanout(d) == 2 && sum.pins.contains(&d) {
                compose(sum, data, d).inspect(|_| composed += 1)
            } else if self.fanout(s) == 1 && sum.pins.len() == 6 && data.pins.len() >= 2 {
                factor(sum, data, d).inspect(|_| factored += 1)
            } else {
                None
            };
            if let Some(lut) = replacement {
                apply(&lut);
                changed.insert(s);
            }
        }
        (composed, factored)
    }
}

// The S and DI LUTs can share a physical site with at most five distinct
// inputs. Remove an S dependency on DI by evaluating both functions inline.
fn compose(sum: &Lut, data: &Lut, d: Wire) -> Option<Lut> {
    let mut pins: Vec<_> = sum.pins.iter().copied().filter(|&p| p != d).collect();
    for p in &data.pins {
        if !pins.contains(p) {
            pins.push(*p);
        }
    }
    if pins.len() > 5 {
        return None;
    }
    let mut init = 0;
    for i in 0..1u64 << pins.len() {
        let input = |p| (i >> pins.iter().position(|&v| v == p).unwrap()) & 1;
        let di = data.eval(input);
        init |= sum.eval(|p| if p == d { di } else { input(p) }) << i;
    }
    Some(Lut {
        name: sum.name.clone(),
        pins,
        init,
    })
}

// A six-input S LUT can sometimes take DI in place of several inputs.
// Reject the rewrite if any two of the 64 assignments alias with different
// outputs. No signal probabilities or don't-care assumptions are needed.
fn factor(sum: &Lut, data: &Lut, d: Wire) -> Option<Lut> {
    if data.pins.len() >= sum.pins.len() || !data.pins.iter().all(|p| sum.pins.contains(p)) {
        return None;
    }
    let mut pins: Vec<_> = sum
        .pins
        .iter()
        .copied()
        .filter(|p| !data.pins.contains(p))
        .collect();
    pins.push(d);
    let (mut init, mut seen) = (0u64, 0u64);
    for i in 0..64u64 {
        let input = |p| (i >> sum.pins.iter().position(|&v| v == p).unwrap()) & 1;
        let di = data.eval(input);
        let idx = address(&pins, |p| if p == d { di } else { input(p) });
        let value = (sum.init >> i) & 1;
        if seen & (1 << idx) != 0 && (init >> idx) & 1 != value {
            return None;
        }
        init |= value << idx;
        seen |= 1 << idx;
    }
    Some(Lut {
        name: sum.name.clone(),
        pins,
        init,
    })
}

pub(in crate::engine) fn product_pairs() -> Result<bool, Stop> {
    match std::env::var("FPGAFLOW_OPENXC7_PRODUCT_PAIRS").as_deref() {
        Ok("off") => Ok(false),
        Ok("auto") | Err(std::env::VarError::NotPresent) => Ok(true),
        _ => Err(Stop::Refused(
            "FPGAFLOW_OPENXC7_PRODUCT_PAIRS must be auto or off".into(),
        )),
    }
}

pub(in crate::engine) fn enabled() -> Result<bool, Stop> {
    match std::env::var("FPGAFLOW_OPENXC7_MAPPING").as_deref() {
        Ok("reference") => Ok(false),
        Ok("auto") | Err(std::env::VarError::NotPresent) => Ok(true),
        _ => Err(Stop::Refused(
            "FPGAFLOW_OPENXC7_MAPPING must be auto or reference".into(),
        )),
    }
}

#[derive(Debug, PartialEq)]
pub(in crate::engine) struct Mapping {
    pub message: String,
    pub shared_enables: bool,
}

pub(in crate::engine) fn prepare(
    gold: Option<&Value>,
    src: &Path,
    top: &str,
    dest: &Path,
    fast_build: bool,
) -> Result<Option<Mapping>, String> {
    // Large designs that need no changes incur no second copy of the JSON.
    use std::borrow::Cow;
    let mut netlist = match gold {
        Some(value) => Cow::Borrowed(value),
        None => Cow::Owned(read_netlist(src)?),
    };
    let Some(mut circuit) = Circuit::parse(&netlist["modules"][top]) else {
        return Ok(None);
    };
    let mut saved = 0;
    // A fast build has one placement budget. Try the denser XOR basis
    // directly and keep the regular rewrite for ineligible networks.
    let dense = if fast_build {
        circuit.parity(true)
    } else {
        None
    };
    let group_sinks = dense.is_some();
    if let Some(rewrite) = dense.or_else(|| circuit.parity(false)) {
        let module = &mut netlist.to_mut()["modules"][top];
        saved = rewrite.apply(module);
        circuit = Circuit::parse(module).ok_or("cannot index rewritten XOR network")?;
    }
    let (counters, comparisons) =
        if let Some(plan) = arithmetic::plan(&netlist["modules"][top], &circuit, false) {
            let module = &mut netlist.to_mut()["modules"][top];
            let result = plan.apply(module);
            circuit = Circuit::parse(module).ok_or("cannot index rewritten arithmetic")?;
            result
        } else {
            (0, 0)
        };
    let (composed, factored) =
        circuit.carry(|lut| lut.write(&mut netlist.to_mut()["modules"][top]));
    let (pairs, registers, enables) = if fast_build && !circuit.luts.is_empty() {
        dual::pack_fast(&mut netlist.to_mut()["modules"][top], group_sinks)
            .ok_or("cannot pair this LUT network")?
    } else {
        (0, 0, 0)
    };
    if composed + factored + saved + counters + comparisons + pairs + registers == 0 {
        return Ok(None);
    }
    let bytes = serde_json::to_vec(&netlist).map_err(|e| e.to_string())?;
    let temp = dest.with_extension("tmp");
    fs::write(&temp, bytes)
        .and_then(|_| fs::rename(&temp, dest))
        .map_err(|e| e.to_string())?;
    let mut message = format!("Artix-7 mapping: {composed} carry LUTs composed, {factored} factored, {saved} redundant XOR LUTs removed, {counters} counters grouped, {comparisons} comparisons folded, {pairs} additional LUT pairs.");
    if enables > 0 {
        message.push_str(&format!(
            " {registers} registers use {enables} shared enables."
        ));
    }
    Ok(Some(Mapping {
        message,
        shared_enables: enables > 0,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn lut(name: &str, pins: &[Wire], init: u64) -> Lut {
        Lut {
            name: name.into(),
            pins: pins.to_vec(),
            init,
        }
    }

    #[test]
    fn compose_checks_every_address_and_rejects_a_sixth_pin() {
        let data = lut("d", &[1, 2, 3], 0x6b);
        let sum = lut("s", &[5, 9, 4, 1], 0x3da5);
        let result = compose(&sum, &data, 9).unwrap();
        assert_eq!(result.pins, vec![5, 4, 1, 2, 3]);
        for bits in 0u64..32 {
            let input = |wire: Wire| (bits >> (wire - 1)) & 1;
            let d = data.eval(input);
            assert_eq!(
                result.eval(input),
                sum.eval(|p| if p == 9 { d } else { input(p) })
            );
        }
        assert!(compose(&lut("s", &[4, 5, 6, 9], 1), &data, 9).is_none());
    }

    #[test]
    fn factor_rejects_one_conflicting_row() {
        let data = lut("d", &[3, 1], 6);
        let mut sum = lut("s", &[1, 2, 3, 4, 5, 6], 0x6996966996696996);
        let result = factor(&sum, &data, 7).unwrap();
        assert_eq!(result.pins, vec![2, 4, 5, 6, 7]);
        for i in 0..64u64 {
            let input = |wire: Wire| (i >> (wire - 1)) & 1;
            let d = data.eval(input);
            assert_eq!(
                sum.eval(input),
                result.eval(|p| if p == 7 { d } else { input(p) })
            );
        }
        sum.init ^= 1 << 61;
        assert!(factor(&sum, &data, 7).is_none());
    }

    fn add(module: &mut Value, name: &str, out: Wire, pins: &[Wire], init: u64) {
        module["cells"][name] =
            json!({"hide_name":1,"attributes":{},"connections":{"O":[out]},"parameters":{}});
        lut(name, pins, init).write(module);
    }
    fn design() -> Value {
        let mut m = json!({"cells":{},"ports":{},"netnames":{}});
        add(&mut m, "d", 10, &[1, 2], 6);
        add(&mut m, "s", 11, &[10, 3], 6);
        m["cells"]["c"] = json!({"type":"CARRY4","attributes":{},"connections":{"DI":[10,"0","0","0"],"S":[11,"0","0","0"]},"port_directions":{"S":"input","DI":"input"}});
        m
    }
    #[test]
    fn honors_constraints_ports_and_extra_loads() {
        let mut m = design();
        assert_eq!(
            Circuit::parse(&m).unwrap().carry(|lut| lut.write(&mut m)),
            (1, 0)
        );
        assert_eq!(m["cells"]["s"]["parameters"]["INIT"], "10010110");
        for (ptr, value) in [
            ("/cells/s/attributes", json!({"DONT_TOUCH":"true"})),
            ("/cells/d/attributes", json!({"BEL":"A5LUT"})),
            ("/cells/s/parameters/INIT", json!("01x0")),
            ("/cells/s/connections/I1", json!([10])),
            ("/cells/d/hide_name", json!(0)),
            ("/ports", json!({"bus":{"bits":[10]}})),
            (
                "/netnames",
                json!({"probe":{"bits":[11],"attributes":{"keep":"1"}}}),
            ),
            ("/cells/c/connections/S", json!([11, 10, "0", "0"])),
        ] {
            let mut m = design();
            *m.pointer_mut(ptr).unwrap() = value;
            let before = m.clone();
            assert_eq!(
                Circuit::parse(&m).unwrap().carry(|lut| lut.write(&mut m)),
                (0, 0),
                "{ptr}"
            );
            assert_eq!(before, m);
        }
    }

    #[test]
    fn xor_shares_parity_and_preserves_inversions_and_named_taps() {
        let mut m = json!({"cells":{},"ports":{},"netnames":{"alias":{"bits":[201],"attributes":{},"hide_name":0}}});
        for i in 0..6 {
            let first = 200 + i * 3;
            let output = 300 + i;
            add(&mut m, &format!("a{i}"), first, &[1, 2, 3], 0x96);
            add(&mut m, &format!("b{i}"), first + 1, &[first, 4, 5], 0x69);
            add(&mut m, &format!("c{i}"), first + 2, &[first + 1, 6], 6);
            add(
                &mut m,
                &format!("out{i}"),
                output,
                &[first + 2, i + 7],
                if i == 0 { 9 } else { 6 },
            );
        }
        let c = Circuit::parse(&m).unwrap();
        let count = c.parity(false).unwrap().apply(&mut m);
        let after = Circuit::parse(&m).unwrap();
        assert_eq!(after.luts.len() + count, c.luts.len());
        assert!(after.visible.contains(&201));
        // Evaluate the rewritten LUTs directly for all twelve primary inputs.
        fn evaluate(c: &Circuit, w: Wire, bits: u64) -> u64 {
            if let Some(lut) = c.luts.get(&w) {
                lut.eval(|p| evaluate(c, p, bits))
            } else {
                (bits >> (w - 1)) & 1
            }
        }
        for i in 0..4096 {
            for w in (300..306).chain([201]) {
                assert_eq!(evaluate(&after, w, i), evaluate(&c, w, i));
            }
        }
    }

    #[test]
    fn keeps_reference_and_skips_an_already_mapped_chain() {
        let gold = json!({"modules":{"top":design()}});
        let temp = std::env::temp_dir().join(format!("xc7-test-map-{}", std::process::id()));
        std::fs::create_dir_all(&temp).unwrap();
        let output = temp.join("route_input.json");
        let message = prepare(
            Some(&gold),
            &temp.join("absent.json"),
            "top",
            &output,
            false,
        )
        .unwrap();
        assert!(message.is_some());
        assert_eq!(gold["modules"]["top"], design());
        let mapped = read_netlist(&output).unwrap();
        assert_eq!(mapped["modules"]["top"]["cells"]["s"]["type"], "LUT3");
        let skipped = temp.join("unused.json");
        assert_eq!(
            prepare(None, &output, "top", &skipped, false).unwrap(),
            None
        );
        assert!(!skipped.exists());
        std::fs::remove_file(output).unwrap();
        std::fs::remove_dir(temp).unwrap();
    }

    #[test]
    fn rejects_duplicate_drivers_and_unknown_configuration() {
        let mut module = design();
        add(&mut module, "conflict", 10, &[4, 5], 0x6);
        let blocked = Circuit::parse(&module).unwrap();
        assert!(!blocked.luts.contains_key(&10));
        let mut module = design();
        module["cells"]["d"]["parameters"]["EXTRA"] = json!("1");
        assert!(!Circuit::parse(&module).unwrap().luts.contains_key(&10));
        module["cells"]["d"]["port_directions"] = json!({});
        assert!(Circuit::parse(&module).is_none());
    }
}
