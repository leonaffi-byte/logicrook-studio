// SPDX-License-Identifier: MPL-2.0
//! Carry logic with a single observable result, and registered increments.
//! Never change the verification reference or add a cycle of latency.
use super::*;

pub(super) mod enable;
pub(super) mod shared;

struct Index<'a> {
    cells: &'a serde_json::Map<String, Value>,
    circuit: &'a Circuit,
    drivers: HashMap<Wire, &'a str>,
    next: HashMap<Wire, &'a str>,
    protected: HashSet<Wire>,
    highest: Wire,
}

fn bit(cell: &Value, key: &str) -> Option<Wire> {
    let [pin] = cell["connections"][key].as_array()?.as_slice() else {
        return None;
    };
    pin.as_u64()
}

fn primitive(cell: &Value, ports: usize) -> bool {
    cell["hide_name"] == 1
        && safe_attributes(cell)
        && cell["connections"]
            .as_object()
            .is_some_and(|p| p.len() == ports)
}

fn carry(cell: &Value) -> Option<&Value> {
    let p = &cell["connections"];
    if cell["type"] != "CARRY4"
        || !primitive(cell, 6)
        || !cell["parameters"].as_object()?.is_empty()
        || p["CYINIT"] != json!(["0"])
        || p["CI"].as_array()?.len() != 1
    {
        return None;
    }
    for (name, dir) in [
        ("CO", "output"),
        ("O", "output"),
        ("S", "input"),
        ("DI", "input"),
    ] {
        if p[name].as_array()?.len() != 4 || cell["port_directions"][name] != dir {
            return None;
        }
    }
    (cell["port_directions"]["CI"] == "input" && cell["port_directions"]["CYINIT"] == "input")
        .then_some(p)
}

impl<'a> Index<'a> {
    fn build(module: &'a Value, circuit: &'a Circuit) -> Option<Self> {
        let cells = module["cells"].as_object()?;
        let mut result = Self {
            cells,
            circuit,
            drivers: HashMap::new(),
            next: HashMap::new(),
            protected: HashSet::new(),
            highest: 1,
        };
        for (key, cell) in cells {
            if cell["type"] == "CARRY4" {
                if let Some(w) = bit(cell, "CI") {
                    result.next.insert(w, key);
                }
            }
            for (port, conn) in cell["connections"].as_object()? {
                let direction = cell["port_directions"][port].as_str()?;
                for w in conn.as_array()?.iter().filter_map(Value::as_u64) {
                    result.highest = result.highest.max(w);
                    match direction {
                        "output" if result.drivers.insert(w, key).is_none() => {}
                        "input" => {}
                        _ => {
                            result.protected.insert(w);
                        }
                    }
                }
            }
        }
        for field in ["netnames", "ports"] {
            for v in module[field].as_object()?.values() {
                let lock = field == "ports" || !safe_attributes(v);
                for w in v["bits"].as_array()?.iter().filter_map(Value::as_u64) {
                    result.highest = result.highest.max(w);
                    if lock {
                        result.protected.insert(w);
                    }
                }
            }
        }
        Some(result)
    }
    fn local(&self, w: Wire, loads: usize) -> bool {
        self.circuit.fanout(w) == loads
            && !self.protected.contains(&w)
            && !self.circuit.visible.contains(&w)
    }

    // CI=0, S3=0. Only O3 is observable. The first carry reduces
    // to !S0 & DI0. One LUT5 can then evaluate both remaining muxes.
    fn comparator(&self, name: &str, p: &Value) -> Option<Compare> {
        if p["S"][3] != "0" || p["DI"][3] != "0" {
            return None;
        }
        let out = p["O"][3].as_u64()?;
        if self.circuit.fanout(out) == 0 || self.protected.contains(&out) {
            return None;
        }
        let mut dead = Vec::new();
        for v in p["O"].as_array()?[..3].iter().chain(p["CO"].as_array()?) {
            let w = v.as_u64()?;
            if !self.local(w, 0) {
                return None;
            }
            dead.push(w);
        }
        let s = p["S"][0].as_u64()?;
        let d = p["DI"][0].as_u64()?;
        if s == d || !self.local(s, 1) || !self.local(d, 1) {
            return None;
        }
        let select = self.circuit.luts.get(&s)?;
        let data = self.circuit.luts.get(&d)?;
        let mut pins = select.pins.clone();
        for &w in &data.pins {
            if !pins.contains(&w) {
                pins.push(w);
            }
        }
        if pins.len() > 6 || [s, d, out].iter().any(|q| pins.contains(q)) {
            return None;
        }
        let first = truth(&data.name, pins, |get| {
            data.eval(get) & (1 ^ select.eval(get))
        });
        let [s1, s2, d1, d2] = [
            p["S"][1].as_u64()?,
            p["S"][2].as_u64()?,
            p["DI"][1].as_u64()?,
            p["DI"][2].as_u64()?,
        ];
        let pins = vec![d, s1, s2, d1, d2];
        if pins.iter().collect::<HashSet<_>>().len() != 5 || pins.contains(&out) {
            return None;
        }
        let last = truth(name, pins, |get| {
            if get(s2) == 0 {
                get(d2)
            } else if get(s1) == 0 {
                get(d1)
            } else {
                get(d)
            }
        });
        dead.push(s);
        Some(Compare {
            first,
            last,
            out,
            remove: select.name.clone(),
            dead,
        })
    }

    fn counter(&self, head: &str) -> Option<Counter> {
        let mut result = Counter::default();
        let mut current = head;
        let mut clock = None;
        let mut padded = false;
        loop {
            let cell = self.cells.get(current)?;
            let p = carry(cell)?;
            let first = result.q.is_empty();
            result.remove.push(current.to_owned());
            for j in 0..4 {
                let low = first && j == 0;
                if p["DI"][j] != if low { "1" } else { "0" } {
                    return None;
                }
                let sum = p["O"][j].as_u64()?;
                let co = p["CO"][j].as_u64()?;
                if !self.local(co, usize::from(j == 3 && self.next.contains_key(&co))) {
                    return None;
                }
                result.dead.push(co);
                if p["S"][j] == "0" {
                    if low || !self.local(sum, 0) {
                        return None;
                    }
                    result.dead.push(sum);
                    padded = true;
                    continue;
                }
                if padded {
                    return None;
                }
                let select = p["S"][j].as_u64()?;
                let (q, d) = if low {
                    let inv = *self.drivers.get(&select)?;
                    let c = self.cells.get(inv)?;
                    if c["type"] != "INV"
                        || !primitive(c, 2)
                        || !c["parameters"].as_object()?.is_empty()
                        || bit(c, "O") != Some(select)
                        || c["port_directions"]["I"] != "input"
                        || !self.local(select, 2)
                        || !self.local(sum, 0)
                    {
                        return None;
                    }
                    result.remove.push(inv.to_string());
                    result.dead.push(sum);
                    (bit(c, "I")?, select)
                } else {
                    // The local sum can differ from the original when CE is
                    // low. No other consumer may observe that internal net.
                    if !self.local(sum, 1) {
                        return None;
                    }
                    (select, sum)
                };
                let ff = *self.drivers.get(&q)?;
                let reg = self.cells.get(ff)?;
                let control = match reg["type"].as_str()? {
                    "FDRE" => "R",
                    "FDSE" => "S",
                    _ => return None,
                };
                if !primitive(reg, 5)
                    || reg["port_directions"]["C"] != "input"
                    || reg["port_directions"][control] != "input"
                    || reg["connections"][control].as_array()?.len() != 1
                    || self.protected.contains(&q)
                    || reg["parameters"].as_object()?.keys().any(|k| k != "INIT")
                    || reg["connections"]["CE"] != json!(["1"])
                    || bit(reg, "D") != Some(d)
                    || bit(reg, "Q") != Some(q)
                    || reg["port_directions"]["D"] != "input"
                    || reg["port_directions"]["CE"] != "input"
                {
                    return None;
                }
                let clk = bit(reg, "C")?;
                if clock.replace(clk).is_some_and(|s| s != clk) {
                    return None;
                }
                result.q.push(q);
                result.d.push(d);
                result.ff.push(ff.to_owned());
            }
            if result.q.len() > 256 {
                return None;
            }
            let Some(&next) = self.next.get(&p["CO"][3].as_u64()?) else {
                break;
            };
            if padded {
                return None;
            }
            current = next;
        }
        let n = result.q.len();
        // Short local carry chains already have a dedicated fast path.
        (n >= 16 && result.q.iter().collect::<HashSet<_>>().len() == n).then_some(result)
    }
}

fn truth(name: &str, pins: Vec<Wire>, f: impl Fn(&dyn Fn(Wire) -> u64) -> u64) -> Lut {
    let mut init = 0;
    for i in 0..1u64 << pins.len() {
        let get = |w| (i >> pins.iter().position(|&p| p == w).unwrap()) & 1;
        init |= f(&get) << i;
    }
    Lut {
        name: name.into(),
        pins,
        init,
    }
}

struct Compare {
    first: Lut,
    last: Lut,
    out: Wire,
    remove: String,
    dead: Vec<Wire>,
}

#[derive(Default)]
struct Counter {
    q: Vec<Wire>,
    d: Vec<Wire>,
    ff: Vec<String>,
    remove: Vec<String>,
    dead: Vec<Wire>,
}

// A group advances iff every less significant bit is high. Its local
// increment uses at most five pins. Pack two functions per physical LUT,
// including a group propagate output in the spare half of a full group.
#[derive(Default)]
struct Builder {
    wire: Wire,
    cells: Vec<(String, Value)>,
    enables: Vec<(String, Wire)>,
    reductions: BTreeMap<Vec<Wire>, Wire>,
}

impl Builder {
    fn fresh(&mut self) -> Option<Wire> {
        self.wire = self.wire.checked_add(1).filter(|&w| w < i32::MAX as u64)?;
        Some(self.wire)
    }
    fn emit(&mut self, left: (Lut, Wire), right: Option<(Lut, Wire)>) -> Option<()> {
        let name = String::new();
        let (lo, out) = left;
        let mut c = json!({"hide_name":1,"attributes":{},"parameters":{}});
        if let Some((hi, other)) = right {
            c = dual::combine(&c, &hi, other, &lo, out)?;
        } else {
            lo.write_cell(&mut c, json!([out]));
        }
        self.cells.push((name, c));
        Some(())
    }
    fn all(pins: &[Wire]) -> Lut {
        Lut {
            name: String::new(),
            pins: pins.to_vec(),
            init: 1u64 << ((1usize << pins.len()) - 1),
        }
    }
    fn prefix(&mut self, pins: &[Wire]) -> Option<Wire> {
        if pins.len() == 1 {
            return Some(pins[0]);
        }
        if let Some(w) = self.reductions.get(pins) {
            return Some(*w);
        }
        let output = if pins.len() <= 6 {
            let w = self.fresh()?;
            self.emit((Self::all(pins), w), None)?;
            w
        } else {
            let next = pins
                .chunks(6)
                .map(|q| self.prefix(q))
                .collect::<Option<Vec<_>>>()?;
            self.prefix(&next)?
        };
        self.reductions.insert(pins.to_vec(), output);
        Some(output)
    }
    fn build(&mut self, inc: &Counter) -> Option<()> {
        let mut groups = Vec::new();
        let mut pending = None;
        for (g, bits) in inc.q.chunks(5).enumerate() {
            let offset = g * 5;
            if g != 0 {
                // Consecutive enables are nested ANDs. The 2/3 and 4/5
                // pairs each fit one LUT6_2. Both halves read group
                // propagates directly, with no enable-to-enable path.
                let advance = if let Some(shorter) = pending.take() {
                    let w = self.fresh()?;
                    self.emit(shorter, Some((Self::all(&groups), w)))?;
                    w
                } else if matches!(g, 2 | 4) && offset + bits.len() < inc.q.len() {
                    let w = self.fresh()?;
                    pending = Some((Self::all(&groups), w));
                    w
                } else {
                    self.prefix(&groups)?
                };
                for ff in &inc.ff[offset..offset + bits.len()] {
                    self.enables.push((ff.clone(), advance));
                }
            }
            let sum = |i: usize| {
                let lut = truth("", bits[..=i].to_vec(), |bit| {
                    bit(bits[i]) ^ u64::from(bits[..i].iter().all(|&w| bit(w) == 1))
                });
                (lut, inc.d[offset + i])
            };
            for i in (0..bits.len()).step_by(2) {
                let right = if i + 1 < bits.len() {
                    Some(sum(i + 1))
                } else if offset + bits.len() < inc.q.len() {
                    let pass = self.fresh()?;
                    groups.push(pass);
                    Some((Self::all(bits), pass))
                } else {
                    None
                };
                self.emit(sum(i), right)?;
            }
        }
        Some(())
    }
}

pub(super) struct Rewrite {
    compare: Vec<Compare>,
    counters: Vec<Counter>,
    builder: Builder,
}

// The normal pass leaves short chains on the dedicated carry path.
// The optional area run may try them with the same timing and area
// acceptance checks as the rest of the paired-LUT candidate.
pub(super) fn plan(module: &Value, circuit: &Circuit, area: bool) -> Option<Rewrite> {
    if !module["cells"]
        .as_object()?
        .values()
        .any(|v| v["type"] == "CARRY4")
    {
        return None;
    }
    let idx = Index::build(module, circuit)?;
    let mut builder = Builder {
        wire: idx.highest,
        ..Default::default()
    };
    let mut compare = Vec::new();
    let mut counters = Vec::new();
    for (name, c) in idx.cells {
        let Some(p) = carry(c) else { continue };
        if p["CI"] != json!(["0"]) {
            continue;
        }
        if p["DI"][0] == "1" {
            if let Some(inc) = idx.counter(name) {
                if !area && inc.q.len() < 28 {
                    continue;
                }
                builder.build(&inc)?;
                counters.push(inc);
            }
        } else if let Some(rewrite) = idx.comparator(name, p) {
            compare.push(rewrite);
        }
    }
    if counters.is_empty() && (area || compare.is_empty()) {
        return None;
    }
    // Area can run on an existing placement input with long counters
    // already grouped. Allocate names clear of both it and packer aliases.
    let mut id = 0usize;
    for (name, _) in &mut builder.cells {
        loop {
            *name = format!("$fastinc${id}");
            id += 1;
            if ["", "$LUT5", "$LUT6"]
                .iter()
                .all(|suffix| !idx.cells.contains_key(&format!("{name}{suffix}")))
            {
                break;
            }
        }
    }
    Some(Rewrite {
        compare,
        counters,
        builder,
    })
}

impl Rewrite {
    pub(super) fn pairs(&self) -> usize {
        self.builder
            .cells
            .iter()
            .filter(|(_, cell)| cell["type"] == "LUT6_2")
            .count()
    }

    pub(super) fn apply(self, module: &mut Value) -> (usize, usize) {
        let counts = (self.counters.len(), self.compare.len());
        let mut dead = HashSet::new();
        for cmp in self.compare {
            cmp.first.write(module);
            module["cells"][&cmp.last.name]["connections"]["O"] = json!([cmp.out]);
            cmp.last.write(module);
            module["cells"].as_object_mut().unwrap().remove(&cmp.remove);
            dead.extend(cmp.dead);
        }
        let cells = module["cells"].as_object_mut().unwrap();
        for inc in self.counters {
            for key in inc.remove {
                cells.remove(&key);
            }
            dead.extend(inc.dead);
        }
        for (name, signal) in self.builder.enables {
            cells.get_mut(&name).unwrap()["connections"]["CE"] = json!([signal]);
        }
        for (name, c) in self.builder.cells {
            cells.insert(name, c);
        }
        module["netnames"].as_object_mut().unwrap().retain(|_, v| {
            !v["bits"]
                .as_array()
                .unwrap()
                .iter()
                .filter_map(Value::as_u64)
                .any(|w| dead.contains(&w))
        });
        counts
    }
}

#[cfg(test)]
mod tests;
