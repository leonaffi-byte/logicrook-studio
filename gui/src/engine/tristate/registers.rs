// SPDX-License-Identifier: MPL-2.0
//! Registers and latches that can store `z`. A flip-flop holds only 0 or 1, so such a register becomes two with the same
//! clock, enable, reset and load: one for the value and one for the enable of the pin.
use super::*;

pub(super) const STORES: &[&str] = &[
    "$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce", "$aldff", "$aldffe", "$dlatch", "$adlatch",
];
pub(super) const RESETS: [&str; 2] = ["ARST_VALUE", "SRST_VALUE"];

/// One bit of a flip-flop or latch.
pub(super) struct Register {
    pub cell: String,
    pub index: usize,
    /// The data input, then the input of an asynchronous load, then `z` if a level is `z`.
    pub data: Vec<Bit>,
    /// The reset values and the start value: 0, 1, x or z.
    pub levels: Vec<u8>,
}

impl Register {
    fn inputs(&self) -> &[Bit] {
        &self.data[..self.data.len() - usize::from(self.levels.contains(&b'z'))]
    }
}

/// The value register does not matter while the pin floats.
fn value_level(v: u8) -> u8 {
    if v == b'z' { b'x' } else { v }
}

fn enable_level(v: u8) -> u8 {
    match v {
        b'z' => b'0',
        b'0' | b'1' => b'1',
        _ => b'x',
    }
}

/// Character `i` of a binary text, counted from the right.
pub(super) fn level(text: &str, i: usize) -> Option<u8> {
    let text = text.trim_end().as_bytes();
    text.len().checked_sub(i + 1).map(|k| text[k])
}

fn text(levels: impl DoubleEndedIterator<Item = u8>) -> String {
    levels.rev().map(char::from).collect()
}

/// An asynchronous load of a constant is a reset. Not every device has a load.
fn load_to_reset(cell: &mut Value) {
    let load = bits(&cell["connections"]["AD"]);
    if load.is_empty() || load.iter().any(net) {
        return;
    }
    for table in ["connections", "port_directions", "parameters"] {
        let old = std::mem::take(&mut cell[table]);
        let new = old.as_object().into_iter().flatten().filter(|(k, _)| *k != "AD")
            .map(|(k, v)| (k.replace("ALOAD", "ARST"), v.clone())).collect();
        cell[table] = Value::Object(new);
    }
    cell["type"] = json!(cell["type"].as_str().unwrap_or("").replace("$ald", "$ad"));
    cell["parameters"]["ARST_VALUE"] = json!(text(load.iter().map(|b| match b { 0 => b'0', 1 => b'1', _ => b'x' })));
}

impl Netlist<'_> {
    fn on(&self, nets: &[Bit]) -> Vec<(usize, Bit)> {
        let mut found: Vec<_> = nets.iter().flat_map(|q| self.drivers.get(q).into_iter().flatten().map(move |d| (d, *q)))
            .filter_map(|(d, q)| if let Driver::Register(r) = d { Some((*r, q)) } else { None })
            .collect();
        found.sort_unstable();
        found
    }

    /// Finds the value and the enable of every register on `nets`. Returns the resolved nets behind them.
    ///
    /// Each register starts out as one that never stores `z`, and all bits of a word with the same reset and start value
    /// share one enable. Both are kept as long as they follow from themselves, also when a register holds its old value.
    pub(super) fn settle(&mut self, nets: &[Bit], floating: &HashSet<Bit>) -> Result<HashMap<Bit, Drive>, String> {
        let registers = self.on(nets);
        let mut values = Vec::new();
        for &(r, q) in &registers {
            let both = self.bidirectional.contains(&q);
            if !both && self.drivers[&q].len() == 1 {
                values.push(q);
                continue;
            }
            if self.unclear.contains(&q) {
                return Err(format!(
                    "Registers with different start values drive {}. Give them the same start value.", self.name(q)
                ));
            }
            // The register and the net are one here, so there is no telling which of the two is read.
            let inputs = self.registers[r].inputs().to_vec();
            if (both && self.used(q)) || inputs.contains(&q) || self.behind(inputs, floating).contains(&q) {
                return Err(format!(
                    "{} can store 'z', shares net {} with other drivers and is read again. The build cannot tell the register \
                     from the net. Store the value in a separate register and assign it to the net.",
                    capital(&self.place_of(Driver::Register(r))), self.name(q)
                ));
            }
            values.push(self.fresh());
        }
        // The enable of each register: None if it is always on, else its group.
        let mut groups: Vec<Bit> = Vec::new();
        let mut found: BTreeMap<(String, Vec<u8>), usize> = BTreeMap::new();
        let mut group = Vec::new();
        for &(r, _) in &registers {
            let levels: Vec<u8> = self.registers[r].levels.iter().copied().map(enable_level).collect();
            group.push(levels.contains(&b'0').then(|| {
                *found.entry((self.registers[r].cell.clone(), levels)).or_insert_with(|| {
                    groups.push(0);
                    groups.len() - 1
                })
            }));
        }
        groups.iter_mut().for_each(|g| *g = self.fresh());
        for ((&(r, _), &value), group) in registers.iter().zip(&values).zip(&group) {
            self.stored.insert(r, (Some(value), group.map_or(1, |g| groups[g])));
        }
        // Registers whose data passes fewer other registers come first, so a long chain takes few rounds.
        let depth = self.depth(nets);
        let mut steps: BTreeMap<usize, Vec<usize>> = BTreeMap::new();
        for (k, (_, q)) in registers.iter().enumerate() {
            steps.entry(depth[q]).or_default().push(k);
        }
        loop {
            let mut known = HashMap::from([(Z, (None, 0))]);
            let mut split: BTreeMap<(Option<usize>, String, Vec<u8>, Vec<Bit>), usize> = BTreeMap::new();
            let (mut kept, mut changed) = (HashSet::new(), false);
            for step in steps.values() {
                let mut moved = Vec::new();
                for &k in step {
                    let r = registers[k].0;
                    let inputs = self.registers[r].inputs().to_vec();
                    let mut enables = Vec::new();
                    for d in inputs {
                        enables.push(self.drive(d, floating, &mut known)?.1);
                    }
                    if group[k].is_none() && enables.iter().all(|e| self.always(*e)) {
                        continue;
                    }
                    let register = &self.registers[r];
                    // A register that turned out to float joins the others of this round. The next round compares them.
                    let enables = if group[k].is_some() { enables } else { Vec::new() };
                    let key = (group[k], register.cell.clone(), register.levels.iter().copied().map(enable_level).collect(), enables);
                    let next = match (split.get(&key), group[k]) {
                        (Some(&g), _) => g,
                        (None, Some(g)) if kept.insert(g) => g,
                        _ => {
                            let b = self.fresh();
                            groups.push(b);
                            groups.len() - 1
                        }
                    };
                    split.insert(key, next);
                    if group[k] != Some(next) {
                        moved.push((k, next));
                    }
                }
                if !moved.is_empty() {
                    changed = true;
                    known = HashMap::from([(Z, (None, 0))]);
                }
                for (k, g) in moved {
                    group[k] = Some(g);
                    self.stored.insert(registers[k].0, (Some(values[k]), groups[g]));
                }
            }
            if !changed {
                return Ok(known);
            }
        }
    }

    /// The most registers that data passes on its way to each of `nets`, without going round a loop.
    fn depth(&self, nets: &[Bit]) -> HashMap<Bit, usize> {
        // None marks a net whose sources are still open.
        let mut depth: HashMap<Bit, Option<usize>> = HashMap::new();
        let mut stack: Vec<(Bit, bool)> = nets.iter().map(|b| (*b, false)).collect();
        while let Some((b, ready)) = stack.pop() {
            let drivers = self.drivers.get(&b).into_iter().flatten();
            if ready {
                let most = drivers.map(|d| {
                    let before = self.sources(*d).iter().filter_map(|s| *depth.get(s)?).max().unwrap_or(0);
                    before + usize::from(matches!(d, Driver::Register(_)))
                }).max();
                depth.insert(b, Some(most.unwrap_or(0)));
            } else if !depth.contains_key(&b) {
                depth.insert(b, None);
                stack.push((b, true));
                stack.extend(drivers.flat_map(|d| self.sources(*d)).filter(|s| nets.binary_search(s).is_ok()).map(|s| (*s, false)));
            }
        }
        depth.into_iter().filter_map(|(b, d)| Some((b, d?))).collect()
    }

    /// Splits the registers on `nets` into value and enable.
    pub(super) fn split(&mut self, nets: &[Bit], known: &HashMap<Bit, Drive>) {
        let mut words: BTreeMap<String, Vec<(usize, Bit)>> = BTreeMap::new();
        for (r, q) in self.on(nets) {
            words.entry(self.registers[r].cell.clone()).or_default().push((r, q));
        }
        for (name, word) in words {
            let old = self.module["cells"][&name].clone();
            let pins: Vec<&str> = ["D", "AD"].into_iter().filter(|p| old["connections"].get(*p).is_some()).collect();
            let resets: Vec<&str> = RESETS.into_iter().filter(|p| old["parameters"].get(*p).is_some()).collect();
            let input = |b: Bit| known.get(&b).copied().unwrap_or((Some(b), 1));
            let mut value = old.clone();
            let mut enables: Vec<(Bit, usize)> = Vec::new();
            let start = self.registers[word[0].0].levels.len() - 1;
            for &(r, q) in &word {
                let register = &self.registers[r];
                let (net, enable) = self.stored[&r];
                let net = net.unwrap_or(q);
                for (pin, &b) in pins.iter().zip(register.inputs()) {
                    let b = if self.bidirectional.contains(&b) { Some(b) } else { input(b).0 };
                    value["connections"][*pin][register.index] = wire(b.unwrap_or(X));
                }
                value["connections"]["Q"][register.index] = wire(net);
                self.starts.insert(net, value_level(register.levels[start]));
                if net != q {
                    self.starts.insert(q, b'x');
                }
                if enable != 1 && !enables.iter().any(|(e, _)| *e == enable) {
                    enables.push((enable, r));
                }
            }
            for p in &resets {
                value["parameters"][*p] = json!(old["parameters"][*p].as_str().unwrap_or("").replace('z', "x"));
            }
            load_to_reset(&mut value);
            self.module["cells"][&name] = value;
            let base = self.declared(word[0].1).unwrap_or_else(|| "tristate".into());
            if !enables.is_empty() {
                let mut twin = old;
                for (k, pin) in pins.iter().enumerate() {
                    let read = |r: usize| {
                        let b = self.registers[r].data[k];
                        if self.bidirectional.contains(&b) { 1 } else { input(b).1 }
                    };
                    twin["connections"][*pin] = enables.iter().map(|(_, r)| wire(read(*r))).collect();
                }
                for (k, p) in resets.iter().enumerate() {
                    twin["parameters"][*p] = json!(text(enables.iter().map(|(_, r)| enable_level(self.registers[*r].levels[k]))));
                }
                twin["connections"]["Q"] = enables.iter().map(|(e, _)| wire(*e)).collect();
                twin["parameters"]["WIDTH"] = constant(enables.len());
                load_to_reset(&mut twin);
                let mut other = format!("{name}$enable");
                while self.module["cells"].get(&other).is_some() {
                    other.push('$');
                }
                self.module["cells"][other] = twin;
                for (e, r) in &enables {
                    self.starts.insert(*e, enable_level(self.registers[*r].levels[start]));
                }
                self.labels.push((format!("{base}_enable"), enables.iter().map(|(e, _)| *e).collect()));
            }
            self.labels.push((format!("{base}_value"), word.iter().filter_map(|(r, _)| self.stored[r].0).collect()));
        }
    }

    /// Names the new nets, so reports show `y_value` and `y_enable` for a register `y`, and moves the start values.
    pub(super) fn label(&mut self) {
        let mut named: HashSet<Bit> = self.module["netnames"].as_object().into_iter().flatten()
            .filter(|(_, v)| v["hide_name"] != 1).flat_map(|(_, v)| bits(&v["bits"])).collect();
        for (name, nets) in std::mem::take(&mut self.labels) {
            let nets: Vec<Bit> = nets.into_iter().filter(|b| named.insert(*b)).collect();
            if nets.is_empty() {
                continue;
            }
            let mut name = name;
            while self.module["netnames"].get(&name).is_some() || self.module["cells"].get(&name).is_some() {
                name.push('_');
            }
            self.module["netnames"][name] = json!({
                "hide_name": 0, "bits": nets, "attributes": {"init": "x".repeat(nets.len())},
            });
        }
        for (_, net) in self.module["netnames"].as_object_mut().into_iter().flatten() {
            let Some(old) = net["attributes"]["init"].as_str() else { continue };
            let new = text(bits(&net["bits"]).into_iter().enumerate().map(|(i, b)| {
                self.starts.get(&b).copied().or(level(old, i)).unwrap_or(b'x')
            }));
            if new.bytes().all(|v| v == b'x') {
                if let Some(attributes) = net["attributes"].as_object_mut() {
                    attributes.remove("init");
                }
            } else {
                net["attributes"]["init"] = json!(new);
            }
        }
    }
}

fn capital(text: &str) -> String {
    let mut chars = text.chars();
    chars.next().map_or_else(String::new, |c| c.to_uppercase().chain(chars).collect())
}
