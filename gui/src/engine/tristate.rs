// SPDX-License-Identifier: MPL-2.0
//! Outputs that can float.
//!
//! Yosys's `tribuf` pass only knows `enable ? value : z` for a whole word that drives one port. It leaves the `z`
//! of a case statement, a nested choice, a partly floating word and a constant in place. Later passes turn such a
//! `z` into a level, so the pin drives where the source lets it float. This module reads the design after
//! `proc; flatten`, before any optimization, and gives every such pin one `$tribuf` with a value and an enable. A
//! register that can store `z` becomes two registers.
//! The result replaces the sources for synthesis. Designs that `tribuf` maps correctly keep their usual flow.
use super::*;
use serde_json::{json, Map};
use std::collections::BTreeSet;

#[path = "tristate/always.rs"]
mod always;
#[path = "tristate/registers.rs"]
mod registers;
use registers::{Register, RESETS, STORES};

const DESIGN_FILE: &str = "tristate.json";
const LATCH_FILE: &str = "tristate.il";
const LOG_FILE: &str = "tristate.log";
/// Names the nets that stand for a constant `z` in a design with latches.
const CUT: &str = "$float$";

/// A net of the JSON netlist. Constants 0 and 1 use the two numbers that Yosys never assigns.
type Bit = u64;
const Z: Bit = u64::MAX;
const X: Bit = u64::MAX - 1;

fn bit(v: &Value) -> Bit {
    match v.as_str() {
        Some("0") => 0,
        Some("1") => 1,
        Some("z") => Z,
        Some(_) => X,
        None => v.as_u64().unwrap_or(X),
    }
}

fn bits(v: &Value) -> Vec<Bit> {
    v.as_array().into_iter().flatten().map(bit).collect()
}

fn wire(b: Bit) -> Value {
    match b {
        0 => json!("0"),
        1 => json!("1"),
        Z => json!("z"),
        X => json!("x"),
        net => json!(net),
    }
}

/// Which outputs the simulation check may leave out when the RTL shows `z`.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(super) struct Floating {
    /// The sources have tri-state logic, so `z` in the RTL means that the pin must float.
    strict: bool,
    /// Output bits that a net without any driver can reach. Their `z` is no request to float.
    undriven: BTreeSet<(String, usize)>,
}

impl Floating {
    /// Whether the routed netlist must float when this output bit floats in the RTL.
    pub(super) fn compared(&self, port: &str, index: usize) -> bool {
        self.strict && !self.undriven.contains(&(port.to_string(), index))
    }

    #[cfg(test)]
    pub(super) fn all_but(undriven: &[(&str, usize)]) -> Self {
        Self { strict: true, undriven: undriven.iter().map(|(p, i)| (p.to_string(), *i)).collect() }
    }
}

/// What synthesis and the checks need to know about the tri-state logic of a design.
#[derive(Default)]
pub(super) struct Plan {
    /// Reads the rewritten design in place of the sources.
    pub read: Option<String>,
    pub notes: Vec<String>,
    pub floating: Floating,
}

// ---- 1. a cheap look at the sources

/// Words that can make a net float without a `z` in the text: gate primitives, strengths and the pad cells of the
/// supported families.
const WORDS: &[&str] = &[
    "bufif0", "bufif1", "notif0", "notif1", "nmos", "pmos", "cmos", "rnmos", "rpmos", "rcmos", "tran", "tranif0",
    "tranif1", "rtran", "rtranif0", "rtranif1", "highz0", "highz1", "SB_IO", "SB_IO_OD", "SB_IO_I3C", "SB_GB_IO",
    "TRELLIS_IO", "OBZ", "OBZPU", "BB", "BBPU", "BBPD", "BBW", "TBUF", "TLVDS_TBUF", "ELVDS_TBUF", "IOBUF",
    "TLVDS_IOBUF", "ELVDS_IOBUF", "OBUFT", "OBUFTDS", "IOBUFDS", "IOBUFE3", "CC_TOBUF", "CC_IOBUF", "MISTRAL_IO",
];

#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct Scan {
    /// A net may float. Also set when the text alone cannot tell.
    floats: bool,
    keeps_hierarchy: bool,
    /// Modules with a `notif0` gate.
    notif0: BTreeSet<String>,
}

/// Looks for `z` digits and tri-state primitives outside comments and strings. A `?` digit is a `z` too. A macro
/// that completes a literal and an include that is not next to the sources count as undecided.
fn scan_text(text: &[u8], include: &mut dyn FnMut(&str) -> bool) -> Scan {
    let mut scan = Scan::default();
    let word = |b: u8| b.is_ascii_alphanumeric() || b == b'_' || b == b'$';
    let at = |i: usize| text.get(i).copied().unwrap_or(0);
    let (mut module, mut named) = (Vec::new(), true);
    let mut i = 0;
    while i < text.len() {
        match text[i] {
            b'/' if at(i + 1) == b'/' => {
                while i < text.len() && text[i] != b'\n' {
                    i += 1;
                }
            }
            b'/' if at(i + 1) == b'*' => {
                i += 2;
                while i < text.len() && !(text[i] == b'*' && at(i + 1) == b'/') {
                    i += 1;
                }
                i += 2;
            }
            b'"' => {
                i += 1;
                while i < text.len() && text[i] != b'"' {
                    i += if text[i] == b'\\' { 2 } else { 1 };
                }
                i += 1;
            }
            b'\'' => {
                i += 1;
                if matches!(at(i), b's' | b'S') {
                    i += 1;
                }
                match at(i).to_ascii_lowercase() {
                    b'z' | b'`' => scan.floats = true,
                    b'b' | b'o' | b'd' | b'h' => {
                        i += 1;
                        while at(i).is_ascii_whitespace() {
                            i += 1;
                        }
                        let start = i;
                        while word(at(i)) || matches!(at(i), b'?' | b'`') {
                            scan.floats |= !(at(i).is_ascii_hexdigit() || matches!(at(i), b'x' | b'X' | b'_'));
                            i += 1;
                        }
                        // The digits come from somewhere else.
                        scan.floats |= i == start;
                    }
                    _ => {}
                }
            }
            b'`' => {
                let start = i + 1;
                i = start;
                while word(at(i)) {
                    i += 1;
                }
                if &text[start..i] == b"include" {
                    let rest = String::from_utf8_lossy(&text[i..text.len().min(i + 1024)]).into_owned();
                    let name = rest.trim_start().strip_prefix('"').and_then(|s| s.split_once('"'));
                    scan.floats |= !name.is_some_and(|(name, _)| include(name));
                }
            }
            b if word(b) => {
                let start = i;
                while word(at(i)) {
                    i += 1;
                }
                let found = &text[start..i];
                scan.floats |= WORDS.iter().any(|w| w.as_bytes() == found);
                scan.keeps_hierarchy |= found == b"keep_hierarchy";
                match found {
                    b"module" | b"macromodule" => named = false,
                    b"notif0" => { scan.notif0.insert(String::from_utf8_lossy(&module).into_owned()); }
                    b"automatic" | b"static" => {}
                    _ if !named => (module, named) = (found.to_vec(), true),
                    _ => {}
                }
            }
            _ => i += 1,
        }
    }
    scan
}

/// The Verilog files that Yosys reads, with everything they include. `dirs` are its include folders.
fn scan(files: &[PathBuf], dirs: &[&Path]) -> Scan {
    let mut total = Scan::default();
    let mut seen: HashSet<PathBuf> = files.iter().cloned().collect();
    let mut queue = files.to_vec();
    while let Some(path) = queue.pop() {
        let Ok(text) = fs::read(&path) else {
            total.floats = true;
            continue;
        };
        let near = path.parent().unwrap_or(Path::new("")).to_path_buf();
        let found = scan_text(&text, &mut |name| {
            let hits: Vec<_> = std::iter::once(near.as_path())
                .chain(dirs.iter().copied())
                .map(|dir| dir.join(name))
                .filter(|p| p.is_file())
                .collect();
            let known = !hits.is_empty();
            queue.extend(hits.into_iter().filter(|p| seen.insert(p.clone())));
            known
        });
        total.floats |= found.floats;
        total.keeps_hierarchy |= found.keeps_hierarchy;
        total.notif0.extend(found.notif0);
    }
    total
}

// ---- 2. the elaborated design

/// One output bit of a multiplexer: `data[0]` when no select is on, else `data[k + 1]` for select `k`.
struct Choice {
    cell: String,
    index: usize,
    data: Vec<Bit>,
    select: Vec<Bit>,
}

/// A cell that hands on a `z` in a way that is not followed here: a shift, an index, a memory or an assignment to a
/// selected bit. The data of a memory counts only while its write enable is on.
#[derive(Default)]
struct Carrier {
    cell: String,
    data: Vec<(Bit, Bit)>,
    out: Vec<Bit>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Driver {
    Choice(usize),
    Register(usize),
    Other,
}

/// The value and the enable of a net. No value means that it never matters.
type Drive = (Option<Bit>, Bit);

struct Netlist<'a> {
    module: &'a mut Value,
    choices: Vec<Choice>,
    registers: Vec<Register>,
    carriers: Vec<Carrier>,
    drivers: BTreeMap<Bit, Vec<Driver>>,
    /// Nets that logic, a select or a register other than its data input reads.
    readers: HashSet<Bit>,
    /// Nets that a choice or a register hands on, and those that a plain assignment copies.
    handed: HashSet<Bit>,
    copied: HashSet<Bit>,
    /// The nets at the other end of each plain assignment, in both directions. The usual flow merges the two.
    copies: HashMap<Bit, Vec<Bit>>,
    /// Pins of a primitive whose directions are not known here.
    unknown: HashSet<Bit>,
    inputs: HashSet<Bit>,
    bidirectional: HashSet<Bit>,
    /// Output and bidirectional ports by net.
    pins: BTreeMap<Bit, Vec<(String, usize)>>,
    /// Nets with registers that have different start values.
    unclear: HashSet<Bit>,
    /// The value and the enable of a register.
    stored: HashMap<usize, Drive>,
    /// Start values that differ from those of the source.
    starts: HashMap<Bit, u8>,
    /// Names for new nets.
    labels: Vec<(String, Vec<Bit>)>,
    next: Bit,
    made: HashMap<(String, Vec<Bit>), Bit>,
    logic: Option<HashMap<Bit, (String, usize)>>,
    proven: HashMap<(Bit, Bit), bool>,
}

fn cells(module: &Value) -> impl Iterator<Item = (&String, &Value)> {
    module["cells"].as_object().into_iter().flatten()
}

fn net(b: &Bit) -> bool {
    (2..X).contains(b)
}

fn gate_name(y: Bit) -> String {
    format!("$tristate${y}")
}

fn constant(v: usize) -> Value {
    json!(format!("{v:032b}"))
}

impl<'a> Netlist<'a> {
    fn new(module: &'a mut Value) -> Self {
        let mut n = Netlist {
            choices: Vec::new(),
            registers: Vec::new(),
            carriers: Vec::new(),
            drivers: BTreeMap::new(),
            readers: HashSet::new(),
            handed: HashSet::new(),
            copied: HashSet::new(),
            copies: HashMap::new(),
            unknown: HashSet::new(),
            inputs: HashSet::new(),
            bidirectional: HashSet::new(),
            pins: BTreeMap::new(),
            unclear: HashSet::new(),
            stored: HashMap::new(),
            starts: HashMap::new(),
            labels: Vec::new(),
            next: 1,
            made: HashMap::new(),
            logic: None,
            proven: HashMap::new(),
            module,
        };
        let names = n.module["netnames"].as_object().into_iter().flatten();
        n.next = names.flat_map(|(_, v)| bits(&v["bits"])).filter(net).fold(n.next, Bit::max);
        for (name, port) in n.module["ports"].as_object().into_iter().flatten() {
            for (i, b) in bits(&port["bits"]).into_iter().enumerate() {
                n.next = n.next.max(if net(&b) { b } else { 1 });
                if port["direction"] == "input" {
                    n.inputs.insert(b);
                    continue;
                }
                if port["direction"] == "inout" && net(&b) {
                    n.bidirectional.insert(b);
                }
                n.pins.entry(b).or_default().push((name.clone(), i));
            }
        }
        let mut start: HashMap<Bit, u8> = HashMap::new();
        // Yosys assigns to a selected bit with a mask, from cells at the place of the statement.
        let mut masked = HashSet::new();
        for (name, v) in n.module["netnames"].as_object().into_iter().flatten() {
            if let Some(init) = v["attributes"]["init"].as_str() {
                for (i, b) in bits(&v["bits"]).into_iter().enumerate() {
                    match registers::level(init, i) {
                        Some(v) if v != b'x' && *start.entry(b).or_insert(v) != v => { n.unclear.insert(b); }
                        _ => {}
                    }
                }
            }
            if name.contains("$bitselwrite$") {
                masked.extend(v["attributes"]["src"].as_str());
            }
        }
        let mut memories: BTreeMap<&str, Carrier> = BTreeMap::new();
        for (name, cell) in cells(n.module) {
            let kind = cell["type"].as_str().unwrap_or("");
            let pin = |p: &str| bits(&cell["connections"][p]);
            let connections = || cell["connections"].as_object().into_iter().flatten();
            n.next = connections().flat_map(|(_, v)| bits(v)).filter(net).fold(n.next, Bit::max);
            if matches!(kind, "$mux" | "$pmux" | "$tribuf" | "$_BUF_" | "$buf" | "$pos") {
                let (a, b, y) = (pin("A"), pin("B"), pin("Y"));
                let select = pin(match kind { "$tribuf" => "EN", "$mux" | "$pmux" => "S", _ => "" });
                let signed = cell["parameters"]["A_SIGNED"].as_str().is_some_and(|v| v.ends_with('1'));
                let fill = if signed { a.last().copied().unwrap_or(0) } else { 0 };
                for (i, &out) in y.iter().enumerate() {
                    let data = match kind {
                        "$tribuf" => vec![Z, a[i]],
                        "$mux" | "$pmux" => {
                            std::iter::once(a[i]).chain((0..select.len()).map(|k| b[i + k * y.len()])).collect()
                        }
                        _ => vec![a.get(i).copied().unwrap_or(fill)],
                    };
                    if kind == "$_BUF_" {
                        n.copies.entry(out).or_default().push(data[0]);
                        n.copies.entry(data[0]).or_default().push(out);
                        n.copied.insert(data[0]);
                    } else {
                        n.handed.extend(&data);
                    }
                    n.drivers.entry(out).or_default().push(Driver::Choice(n.choices.len()));
                    n.choices.push(Choice { cell: name.clone(), index: i, data, select: select.clone() });
                }
                n.readers.extend(select);
                continue;
            }
            let register = STORES.contains(&kind);
            if register {
                let resets: Vec<&str> = RESETS.iter().filter_map(|p| cell["parameters"][*p].as_str()).collect();
                let inputs = [pin("D"), pin("AD")];
                for (i, &q) in pin("Q").iter().enumerate() {
                    let levels: Vec<u8> = resets.iter().map(|v| registers::level(v, i).unwrap_or(b'x'))
                        .chain([start.get(&q).copied().unwrap_or(b'x')]).collect();
                    let mut data: Vec<Bit> = inputs.iter().filter_map(|s| s.get(i)).copied().collect();
                    n.handed.extend(&data);
                    if levels.contains(&b'z') {
                        data.push(Z);
                    }
                    n.drivers.entry(q).or_default().push(Driver::Register(n.registers.len()));
                    n.registers.push(Register { cell: name.clone(), index: i, data, levels });
                }
            }
            let mask = matches!(kind, "$and" | "$or") && cell["attributes"]["src"].as_str().is_some_and(|s| masked.contains(s));
            let (data, out): (&[&str], &str) = match kind {
                "$shift" | "$shiftx" | "$shl" | "$shr" | "$sshl" | "$sshr" | "$bmux" | "$demux" => (&["A"], "Y"),
                "$bwmux" => (&["A", "B"], "Y"),
                "$ff" | "$dffsr" | "$dffsre" | "$dlatchsr" => (&["D"], "Q"),
                "$memwr" | "$memwr_v2" | "$meminit" | "$meminit_v2" => (&["DATA"], ""),
                "$memrd" | "$memrd_v2" => (&[], "DATA"),
                "$mem" | "$mem_v2" => (&["WR_DATA"], "RD_DATA"),
                _ if mask => (&["A", "B"], "Y"),
                _ => (&[], ""),
            };
            if !data.is_empty() || !out.is_empty() {
                let mut one = Carrier::default();
                let memory = cell["parameters"]["MEMID"].as_str();
                let carrier = memory.map_or(&mut one, |id| memories.entry(id).or_default());
                if !data.is_empty() {
                    carrier.cell = name.clone();
                }
                let write = if kind.starts_with("$memwr") { pin("EN") } else { Vec::new() };
                let all = data.iter().flat_map(|p| pin(p)).enumerate();
                carrier.data.extend(all.map(|(i, b)| (b, write.get(i).copied().unwrap_or(1))));
                carrier.out.extend(pin(out));
                if memory.is_none() {
                    n.carriers.push(one);
                }
            }
            for (p, v) in connections() {
                match cell["port_directions"][p].as_str() {
                    _ if register && matches!(p.as_str(), "D" | "AD" | "Q") => {}
                    Some("output") => {
                        for b in bits(v) {
                            n.drivers.entry(b).or_default().push(Driver::Other);
                        }
                    }
                    Some("input") => n.readers.extend(bits(v)),
                    _ => n.unknown.extend(bits(v)),
                }
            }
        }
        n.carriers.extend(memories.into_values());
        n
    }

    fn sources(&self, d: Driver) -> &[Bit] {
        match d {
            Driver::Choice(c) => &self.choices[c].data,
            Driver::Register(r) => &self.registers[r].data,
            Driver::Other => &[],
        }
    }

    /// Every net that one of `start` reaches through choices and registers. Reading a bidirectional pin gives a
    /// level, so the search for `z` stops there.
    fn reach(&self, start: impl IntoIterator<Item = Bit>) -> HashSet<Bit> {
        self.follow(start, &self.users(false))
    }

    /// The nets that each net can hand a `z` to. `carried` also counts the cells that are not followed.
    fn users(&self, carried: bool) -> HashMap<Bit, Vec<Bit>> {
        let mut users: HashMap<Bit, Vec<Bit>> = HashMap::new();
        for (&out, drivers) in &self.drivers {
            for &b in drivers.iter().flat_map(|d| self.sources(*d)) {
                users.entry(b).or_default().push(out);
            }
        }
        for c in self.carriers.iter().filter(|_| carried) {
            for (b, _) in &c.data {
                users.entry(*b).or_default().extend(&c.out);
            }
        }
        users
    }

    fn follow(&self, start: impl IntoIterator<Item = Bit>, users: &HashMap<Bit, Vec<Bit>>) -> HashSet<Bit> {
        let mut found: HashSet<Bit> = start.into_iter().collect();
        let mut queue: Vec<Bit> = found.iter().copied().collect();
        while let Some(b) = queue.pop() {
            if self.bidirectional.contains(&b) {
                continue;
            }
            for &out in users.get(&b).into_iter().flatten() {
                if found.insert(out) {
                    queue.push(out);
                }
            }
        }
        found
    }

    /// Every floating net that can put a `z` on one of `start`, which must float.
    fn behind(&self, start: Vec<Bit>, floating: &HashSet<Bit>) -> HashSet<Bit> {
        let mut found: HashSet<Bit> = start.iter().copied().collect();
        let mut queue = start;
        while let Some(b) = queue.pop() {
            for &d in self.drivers.get(&b).into_iter().flatten().flat_map(|d| self.sources(*d)) {
                if net(&d) && floating.contains(&d) && !self.bidirectional.contains(&d) && found.insert(d) {
                    queue.push(d);
                }
            }
        }
        found
    }

    /// The declared name of a net, without the bit number.
    fn declared(&self, b: Bit) -> Option<String> {
        if let Some((port, _)) = self.pins.get(&b).and_then(|p| p.first()) {
            return Some(port.clone());
        }
        self.module["netnames"].as_object().into_iter().flatten()
            .filter(|(_, v)| v["hide_name"] != 1 && v["bits"].as_array().is_some_and(|all| all.iter().any(|x| bit(x) == b)))
            .map(|(name, _)| name)
            .min_by_key(|name| (name.len(), name.as_str()))
            .cloned()
    }

    /// The place of the statement that drives a net.
    fn place(&self, b: Bit) -> String {
        self.drivers.get(&b).and_then(|d| d.first()).map_or_else(|| "an internal net".into(), |d| self.place_of(*d))
    }

    fn place_of(&self, mut driver: Driver) -> String {
        // A plain assignment has no place of its own.
        for _ in 0..64 {
            let Driver::Choice(c) = driver else { break };
            let choice = &self.choices[c];
            if self.module["cells"][&choice.cell]["type"] != "$_BUF_" {
                break;
            }
            match self.drivers.get(&choice.data[0]).and_then(|d| d.first()) {
                Some(d) => driver = *d,
                None => break,
            }
        }
        match driver {
            Driver::Choice(c) => self.statement(&self.choices[c].cell),
            Driver::Register(r) => self.statement(&self.registers[r].cell),
            Driver::Other => "an internal net".into(),
        }
    }

    fn statement(&self, cell: &str) -> String {
        let src = self.module["cells"][cell]["attributes"]["src"].as_str().unwrap_or("");
        let first = src.split('|').next().unwrap_or("").trim_start_matches("src/");
        match first.rsplit_once(':') {
            Some((file, range)) => {
                let line: String = range.chars().take_while(char::is_ascii_digit).collect();
                format!("the statement at {file}:{line}")
            }
            None => "an internal net".into(),
        }
    }

    fn name(&self, b: Bit) -> String {
        self.declared(b).unwrap_or_else(|| self.place(b))
    }

    /// Up to four names, without repeats.
    fn list(&self, nets: impl IntoIterator<Item = Bit>) -> String {
        let nets: BTreeSet<Bit> = nets.into_iter().collect();
        let mut names: Vec<_> = nets.iter().take(256).filter_map(|b| self.declared(*b)).collect();
        if names.is_empty() {
            names = nets.iter().take(256).map(|b| self.place(*b)).collect();
        }
        names.sort();
        names.dedup();
        let more = names.len().saturating_sub(4);
        names.truncate(4);
        let text = names.join(", ");
        if more == 0 { text } else { format!("{text} and {more} more") }
    }

    /// The nets that become one with `b` in the usual flow, which has no direction for a plain assignment.
    fn merged(&self, b: Bit) -> HashSet<Bit> {
        let mut found = HashSet::from([b]);
        let mut queue = vec![b];
        // A constant ends the search. No caller accepts one.
        while let Some(b) = queue.pop().filter(net) {
            queue.extend(self.copies.get(&b).into_iter().flatten().filter(|b| found.insert(**b)));
        }
        found
    }

    /// The only driver of a net in the usual flow. None if there are several, or a constant.
    fn only_driver(&self, nets: &HashSet<Bit>) -> Option<Driver> {
        let mut drivers = nets.iter().flat_map(|b| self.drivers.get(b).into_iter().flatten()).filter(|d| match d {
            Driver::Choice(c) => self.module["cells"][&self.choices[*c].cell]["type"] != "$_BUF_",
            _ => true,
        });
        let first = drivers.next().copied();
        first.filter(|_| drivers.next().is_none() && nets.iter().all(|b| net(b) && !self.inputs.contains(b)))
    }

    /// Whether `tribuf` knows this cell: a whole word is either a value or `z`.
    fn buffer(&self, c: usize, floating: &HashSet<Bit>) -> bool {
        let cell = &self.module["cells"][&self.choices[c].cell]["connections"];
        let (a, b) = (bits(&cell["A"]), bits(&cell["B"]));
        let all = |v: &[Bit]| !v.is_empty() && v.iter().all(|b| *b == Z);
        let none = |v: &[Bit]| !v.iter().any(|b| floating.contains(b) && !self.bidirectional.contains(b));
        if cell.get("EN").is_some() {
            none(&a)
        } else {
            bits(&cell["S"]).len() == 1 && ((all(&a) && none(&b)) || (all(&b) && none(&a)))
        }
    }

    /// Whether the usual flow finds the only value of this driver of a net inside the design.
    fn plain(&self, driver: Driver, floating: &HashSet<Bit>) -> bool {
        let Driver::Choice(c) = driver else { return false };
        let from = self.choices[c].data[0];
        if self.module["cells"][&self.choices[c].cell]["type"] != "$_BUF_" {
            return self.buffer(c, floating);
        }
        // The usual flow merges both ends of an assignment, so nothing else may use the other end.
        let alone = self.copies.get(&from).is_some_and(|to| to.len() == 1) && !self.pins.contains_key(&from)
            && ![&self.readers, &self.unknown, &self.handed].iter().any(|nets| nets.contains(&from));
        alone && matches!(self.drivers.get(&from).map(Vec::as_slice), Some([Driver::Choice(c)]) if self.buffer(*c, floating))
    }

    /// Whether `tribuf` turns all of this pin's cell into output buffers.
    fn simple(&self, pin: Bit, floating: &HashSet<Bit>) -> bool {
        let Some(Driver::Choice(c)) = self.only_driver(&self.merged(pin)) else { return false };
        self.buffer(c, floating) && bits(&self.module["cells"][&self.choices[c].cell]["connections"]["Y"]).iter().all(|y| {
            let nets = self.merged(*y);
            let read = |b: &Bit| self.readers.contains(b) || self.unknown.contains(b) || self.handed.contains(b);
            self.only_driver(&nets).is_some()
                && nets.iter().map(|b| self.pins.get(b).map_or(0, Vec::len)).sum::<usize>() == 1
                && (nets.iter().any(|b| self.bidirectional.contains(b)) || !nets.iter().any(read))
        })
    }

    /// Whether anything inside the design reads a net.
    fn used(&self, b: Bit) -> bool {
        [&self.readers, &self.unknown, &self.handed, &self.copied].iter().any(|nets| nets.contains(&b))
    }

    fn fresh(&mut self) -> Bit {
        self.next += 1;
        self.next
    }

    /// Adds a one-bit cell. Its output net also gives the name, so no two cells share one.
    fn cell(&mut self, kind: &str, pins: &[(&str, &[Bit])], parameters: Value, y: Bit) {
        let mut connections = Map::new();
        let mut directions = Map::new();
        for (name, b) in pins {
            connections.insert(name.to_string(), b.iter().copied().map(wire).collect());
            directions.insert(name.to_string(), json!("input"));
        }
        connections.insert("Y".into(), json!([y]));
        directions.insert("Y".into(), json!("output"));
        let name = gate_name(y);
        debug_assert!(self.module["cells"].get(&name).is_none());
        self.module["cells"][name] = json!({
            "hide_name": 1, "type": kind, "parameters": parameters, "attributes": {},
            "port_directions": directions, "connections": connections,
        });
    }

    /// The output of a one-bit cell. Equal cells are made once, so a word shares its enable.
    fn gate(&mut self, kind: &str, pins: &[(&str, &[Bit])], parameters: Value) -> Bit {
        let key = (kind.to_string(), pins.iter().flat_map(|(_, b)| b.iter().copied()).collect::<Vec<_>>());
        if let Some(&y) = self.made.get(&key) {
            return y;
        }
        let y = self.fresh();
        self.cell(kind, pins, parameters, y);
        self.made.insert(key, y);
        y
    }

    fn choose(&mut self, base: Bit, arms: &[(Bit, Bit)]) -> Bit {
        // The selects of a parallel choice exclude each other, so an arm equal to the default adds nothing.
        let (data, select): (Vec<_>, Vec<_>) = arms.iter().copied().filter(|(b, _)| *b != base).unzip();
        let pins: [(&str, &[Bit]); 3] = [("A", &[base]), ("B", &data), ("S", &select)];
        match select.len() {
            0 => base,
            1 if base == 0 && data[0] == 1 => select[0],
            1 => self.gate("$mux", &pins, json!({"WIDTH": constant(1)})),
            n => self.gate("$pmux", &pins, json!({"WIDTH": constant(1), "S_WIDTH": constant(n)})),
        }
    }

    fn either(&mut self, a: Bit, b: Bit) -> Bit {
        match (a, b) {
            (0, b) => b,
            (a, 0) => a,
            (1, _) | (_, 1) => 1,
            _ => self.gate("$or", &[("A", &[a]), ("B", &[b])], json!({"A_SIGNED": constant(0), "B_SIGNED": constant(0),
                "A_WIDTH": constant(1), "B_WIDTH": constant(1), "Y_WIDTH": constant(1)})),
        }
    }

    /// Resolves a net whose choices are all in `known`.
    fn combine(&mut self, b: Bit, known: &HashMap<Bit, Drive>) -> Drive {
        let mut parts: Vec<Drive> = Vec::new();
        for driver in self.drivers.get(&b).cloned().unwrap_or_default() {
            parts.push(match driver {
                Driver::Other => continue,
                Driver::Register(r) => self.stored[&r],
                Driver::Choice(c) => {
                    let level = |d: &Bit| {
                        if self.bidirectional.contains(d) { None } else { known.get(d).copied() }.unwrap_or((Some(*d), 1))
                    };
                    let found: Vec<Drive> = self.choices[c].data.iter().map(level).collect();
                    let select = self.choices[c].select.clone();
                    let arms = || found[1..].iter().zip(&select);
                    let values: Vec<_> = arms().filter_map(|((v, _), s)| Some(((*v)?, *s))).collect();
                    let enables: Vec<_> = arms().map(|((_, e), s)| (*e, *s)).collect();
                    let base = found[0].0.or(values.first().map(|v| v.0));
                    (base.map(|base| self.choose(base, &values)), self.choose(found[0].1, &enables))
                }
            });
        }
        // Several drivers on one net. Only one of them may be on, so any order gives the same value. The same order for
        // each bit of a word gives one enable.
        parts.sort_by_key(|part| part.1);
        let mut total: Drive = (None, 0);
        for (value, enable) in parts {
            let value = match (total.0, value) {
                (Some(old), Some(new)) => Some(self.choose(old, &[(new, enable)])),
                (old, new) => old.or(new),
            };
            total = (value, self.either(total.1, enable));
        }
        total
    }

    /// The value and the enable of what a cell reads from a net.
    fn drive(&mut self, b: Bit, floating: &HashSet<Bit>, known: &mut HashMap<Bit, Drive>) -> Result<Drive, String> {
        if self.bidirectional.contains(&b) || !floating.contains(&b) { Ok((Some(b), 1)) } else { self.resolve(b, floating, known) }
    }

    fn resolve(&mut self, start: Bit, floating: &HashSet<Bit>, known: &mut HashMap<Bit, Drive>) -> Result<Drive, String> {
        let mut open = HashSet::new();
        let mut stack = vec![start];
        while let Some(&b) = stack.last() {
            if known.contains_key(&b) {
                stack.pop();
                continue;
            }
            let pending: Vec<Bit> = self.drivers.get(&b).into_iter().flatten()
                .filter(|d| matches!(d, Driver::Choice(_)))
                .flat_map(|d| self.sources(*d))
                .copied()
                .filter(|d| floating.contains(d) && !self.bidirectional.contains(d) && !known.contains_key(d))
                .collect();
            if pending.is_empty() {
                let result = self.combine(b, known);
                known.insert(b, result);
                stack.pop();
            } else if open.insert(b) {
                stack.extend(pending);
            } else {
                return Err(format!("The tri-state net {} depends on itself.", self.name(b)));
            }
        }
        Ok(known[&start])
    }

    /// The old choices on a net keep their places without a reader.
    fn detach(&mut self, b: Bit) {
        for driver in self.drivers.get(&b).cloned().unwrap_or_default() {
            let Driver::Choice(c) = driver else { continue };
            let (cell, i) = (self.choices[c].cell.clone(), self.choices[c].index);
            let unused = self.fresh();
            self.module["cells"][&cell]["connections"]["Y"][i] = json!(unused);
        }
    }

    fn copy(&mut self, from: Bit, to: Bit) {
        let widths = json!({"A_SIGNED": constant(0), "A_WIDTH": constant(1), "Y_WIDTH": constant(1)});
        self.cell("$pos", &[("A", &[from])], widths, to);
    }

    /// Moves one port bit to its own net.
    fn rewire(&mut self, port: &str, i: usize, b: Bit) {
        for table in ["ports", "netnames"] {
            if self.module[table][port]["bits"].get(i).is_some() {
                self.module[table][port]["bits"][i] = wire(b);
            }
        }
    }
}

#[derive(Debug, Default)]
struct Found {
    /// False if the usual flow handles the design.
    changed: bool,
    /// Output buffers added.
    rewritten: usize,
    notes: Vec<String>,
    undriven: BTreeSet<(String, usize)>,
}

/// Rewrites the module if `tribuf` would not map every floating pin. An error text refuses the design.
fn rewrite(module: &mut Value, always: bool) -> Result<Found, String> {
    let mut n = Netlist::new(module);
    let floating = n.reach([Z]);
    // A copy of a bidirectional pin is a level, and a driver that is never on does not count.
    let floats = |d: &Driver| n.sources(*d).iter().any(|b| floating.contains(b) && !n.bidirectional.contains(b));
    let idle = |d: &Driver| matches!(d, Driver::Choice(c) if n.choices[*c].data.iter().all(|b| *b == Z));
    let mut found = Found::default();

    // Yosys would pick one of the drivers here, so none of these nets may pass.
    let (mut shared, mut inner) = (Vec::new(), Vec::new());
    for (&b, drivers) in &n.drivers {
        let live: Vec<_> = drivers.iter().filter(|d| !idle(d)).collect();
        if !live.iter().any(|d| floats(d)) {
            continue;
        }
        let place = || n.place(b);
        match b {
            0 | 1 => return Err(format!("The net of {} also has a constant driver. Remove one of them.", place())),
            Z => return Err(format!("The net of {} also has a constant 'z' driver. Remove the constant.", place())),
            X => {}
            _ if n.inputs.contains(&b) || !live.iter().all(|d| floats(d)) => return Err(format!(
                "Net {} has a tri-state driver and another driver that is always on. Remove one of them.", n.name(b)
            )),
            _ if live.len() > 1 => {
                shared.push(b);
                if !n.pins.contains_key(&b) && !live.iter().all(|d| n.plain(**d, &floating)) {
                    inner.push(b);
                }
            }
            _ => {}
        }
    }
    if !shared.is_empty() {
        found.notes.push(format!(
            "Several tri-state drivers share {}. They become one driver. Enable only one of them at a time.",
            n.list(shared)
        ));
    }

    // Every floating net that logic reads. A bidirectional pin has a level from outside.
    let inside = floating.iter().copied().filter(|b| net(b) && !n.bidirectional.contains(b) && n.readers.contains(b));
    let inside: Vec<Bit> = inside.collect();
    if !inside.is_empty() {
        found.notes.push(format!(
            "Logic inside the design reads a tri-state net: {}. The device has no internal tri-state nets, so it became \
             ordinary logic. The value that this logic reads is undefined while no driver is on.",
            n.list(inside)
        ));
    }

    // A net without any driver also shows 'z' in the RTL, but the source does not ask for a floating pin.
    let loose = |b: &Bit| net(b) && !n.drivers.contains_key(b) && !n.inputs.contains(b)
        && !n.bidirectional.contains(b) && !n.unknown.contains(b);
    let sources = n.drivers.values().flatten().flat_map(|d| n.sources(*d));
    let undriven = n.reach(sources.chain(n.pins.keys()).copied().filter(loose).collect::<Vec<_>>());
    for (_, ports) in n.pins.iter().filter(|(b, _)| undriven.contains(b) && !floating.contains(b)) {
        found.undriven.extend(ports.iter().cloned());
    }

    let pins: Vec<Bit> = n.pins.keys().copied().filter(|b| floating.contains(b)).collect();
    let carried = carried(&n, &floating);
    let usual = inner.is_empty() && (pins.is_empty() || (!always && pins.iter().all(|p| n.simple(*p, &floating))));
    if usual && carried.is_empty() {
        return Ok(found);
    }
    let start = pins.iter().chain(&inner).copied().chain(carried.iter().map(|c| c.data)).collect();
    let mut nets: Vec<Bit> = n.behind(start, &floating).into_iter().collect();
    nets.sort_unstable();
    let mut known = n.settle(&nets, &floating)?;
    for c in carried {
        // A memory word that is written only while its data is driven never holds a 'z'.
        let enable = n.drive(c.data, &floating, &mut known)?.1;
        if !n.holds(enable, c.write) {
            return Err(format!(
                "Output {} can get its 'z' through {}. The build cannot follow a 'z' through a shift, an index, a memory, an \
                 assignment to a selected bit or a register with both set and reset, so the pin could not float. Use \
                 'enable ? value : 1'bz' for the output, or put (* nowrshmsk *) before a register whose bits you select in \
                 an assignment.",
                n.list(c.pins), n.statement(&c.cell)
            ));
        }
    }
    if usual {
        return Ok(found);
    }

    let mut buffers = Vec::new();
    for &pin in &pins {
        let (value, enable) = n.resolve(pin, &floating, &mut known)?;
        buffers.push((pin, value.unwrap_or(0), if n.always(enable) { 1 } else { enable }));
    }
    // Logic that reads a net with several drivers needs their common value. A register also leaves such a net.
    let mut joined = Vec::new();
    for &b in &nets {
        let shares = n.drivers.get(&b).is_some_and(|d| d.len() > 1 && d.iter().any(|d| matches!(d, Driver::Register(_))));
        if (shares || inner.contains(&b)) && !n.pins.contains_key(&b) {
            joined.push((b, n.resolve(b, &floating, &mut known)?.0.unwrap_or(0)));
        }
    }
    n.split(&nets, &known);
    for (b, value) in joined {
        n.detach(b);
        if n.used(b) {
            n.copy(value, b);
        }
    }
    for (pin, value, enable) in buffers {
        n.detach(pin);
        let repeats = n.bidirectional.contains(&pin);
        // A register that drives only this output keeps its net.
        let own = value == pin;
        if enable == 1 && !repeats {
            if !own {
                n.copy(value, pin);
            }
            continue;
        }
        // Not every device can read an output pad back. Logic that reads this output gets the value before the buffer.
        let inside = pin != Z && !repeats && (own || n.used(pin));
        for (k, (port, i)) in n.pins[&pin].clone().iter().enumerate() {
            // Each output needs its own buffer. An output that repeats a bidirectional pin reads that pin.
            let net = match k {
                _ if pin == Z || inside => n.fresh(),
                0 => pin,
                _ if repeats => continue,
                _ => n.fresh(),
            };
            if net != pin {
                n.rewire(port, *i, net);
                n.starts.insert(net, b'x');
            }
            n.cell("$tribuf", &[("A", &[value]), ("EN", &[enable])], json!({"WIDTH": constant(1)}), net);
            found.rewritten += 1;
        }
        if inside && !own {
            n.copy(value, pin);
        }
    }
    n.label();
    found.changed = true;
    Ok(found)
}

/// Data that can put a `z` on some pins through a cell that is not followed.
struct Carried {
    cell: String,
    data: Bit,
    write: Bit,
    pins: Vec<Bit>,
}

fn carried(n: &Netlist, floating: &HashSet<Bit>) -> Vec<Carried> {
    let enters = |b: &Bit| floating.contains(b) && !n.bidirectional.contains(b);
    let mut found = Vec::new();
    let mut users = None;
    for c in n.carriers.iter().filter(|c| c.data.iter().any(|(b, _)| enters(b))) {
        let reached = n.follow(c.out.iter().copied(), users.get_or_insert_with(|| n.users(true)));
        let pins: Vec<Bit> = n.pins.keys().copied().filter(|b| reached.contains(b)).collect();
        if !pins.is_empty() {
            found.extend(c.data.iter().filter(|(b, _)| enters(b)).map(|&(data, write)| {
                Carried { cell: c.cell.clone(), data, write, pins: pins.clone() }
            }));
        }
    }
    found
}

// ---- 3. the build step

/// Yosys's `proc` with the options of the mapping script. Some of them refuse latches.
fn processes(mapper: &str) -> &'static str {
    let strict = ["synth_ice40", "synth_ecp5", "synth_lattice", "synth_intel_alm", "synth_efinix", "synth_analogdevices"];
    if strict.iter().any(|name| mapper.contains(name)) { "proc -latches error" } else { "proc" }
}

/// Puts a net without a driver in place of every constant `z` in RTLIL from before `proc`. Yosys takes a `z` in a latch
/// for "keep the old value". Start values stay as they are. None if there is no such constant.
fn cut_latch_constants(text: &str) -> Option<String> {
    let lines: Vec<&str> = text.lines().collect();
    // Each module starts with a slot for its new wires.
    let (mut out, mut slot, mut count) = (Vec::new(), 0, 0);
    // An initial block is a process of its own.
    let mut start = false;
    for (i, line) in lines.iter().enumerate() {
        if line.starts_with("  process ") {
            start = lines[i..].iter().take_while(|l| **l != "  end").any(|l| *l == "    sync init");
        }
        if start || !["connect ", "assign "].iter().any(|word| line.trim_start().starts_with(word)) {
            out.push(format!("{line}\n"));
            if line.starts_with("module ") {
                slot = out.len();
                out.push(String::new());
            }
            continue;
        }
        let mut words: Vec<String> = Vec::new();
        for word in line.split(' ') {
            let constant = word.split_once('\'').filter(|(width, digits)| {
                width.parse::<usize>().is_ok() && digits.contains('z') && digits.bytes().all(|c| b"01xzm-".contains(&c))
            });
            let Some((_, digits)) = constant else {
                words.push(word.into());
                continue;
            };
            let mut parts = Vec::new();
            for run in digits.as_bytes().chunk_by(|a, b| (*a == b'z') == (*b == b'z')) {
                parts.push(if run[0] == b'z' {
                    count += 1;
                    out[slot].push_str(&format!("  wire width {} {CUT}{count}\n", run.len()));
                    format!("{CUT}{count}")
                } else {
                    format!("{}'{}", run.len(), String::from_utf8_lossy(run))
                });
            }
            words.push(if parts.len() == 1 { parts.remove(0) } else { format!("{{ {} }}", parts.join(" ")) });
        }
        out.push(words.join(" ") + "\n");
    }
    (count > 0).then(|| out.concat())
}

/// Puts the constants back where the net still has no driver.
fn restore_constants(module: &mut Value) {
    let mut cut: HashSet<Bit> = module["netnames"].as_object().into_iter().flatten()
        .filter(|(name, _)| name.contains(CUT)).flat_map(|(_, v)| bits(&v["bits"])).filter(net).collect();
    for (_, c) in cells(module) {
        for (pin, v) in c["connections"].as_object().into_iter().flatten() {
            if c["port_directions"][pin] != "input" {
                bits(v).iter().for_each(|b| { cut.remove(b); });
            }
        }
    }
    for (_, port) in module["ports"].as_object().into_iter().flatten().filter(|(_, p)| p["direction"] != "output") {
        bits(&port["bits"]).iter().for_each(|b| { cut.remove(b); });
    }
    let put = |all: &mut Value| {
        for b in all.as_array_mut().into_iter().flatten().filter(|b| cut.contains(&bit(b))) {
            *b = json!("z");
        }
    };
    for table in ["ports", "netnames"] {
        module[table].as_object_mut().into_iter().flatten().for_each(|(_, v)| put(&mut v["bits"]));
    }
    for (_, c) in module["cells"].as_object_mut().into_iter().flatten() {
        c["connections"].as_object_mut().into_iter().flatten().for_each(|(_, v)| put(v));
    }
}

/// The initial contents of a memory contain `z`. Yosys makes a memory from a large case statement.
fn stores_z(module: &Value) -> bool {
    cells(module).any(|(_, c)| {
        c["type"].as_str().is_some_and(|t| t.starts_with("$meminit")) && bits(&c["connections"]["DATA"]).contains(&Z)
    })
}

/// Yosys reads `notif0` as `notif1`. A gate with a constant enable leaves no trace, so ask for its module.
fn has_notif(module: &Value, top: &str, gates: &BTreeSet<String>) -> bool {
    let used = |name: &str| name.rsplit(['$', '\\']).any(|part| gates.contains(part));
    gates.contains(top) || cells(module).filter(|(_, c)| c["type"] == "$scopeinfo").any(|(_, c)| {
        ["module", "module_hdlname"].iter().any(|key| c["attributes"][key].as_str().is_some_and(used))
    })
}

fn top_module(netlist: &Value) -> Option<String> {
    let modules = netlist["modules"].as_object()?;
    modules.iter()
        .find(|(_, m)| m["attributes"]["top"].as_str().is_some_and(|v| v.ends_with('1')))
        .map(|(name, _)| name.clone())
}

/// Finds the outputs that can float and rewrites the design if the mapping script would not let them float.
/// Returns at once if the sources have no tri-state logic. `sources` are the Verilog files behind `read`.
#[allow(clippy::too_many_arguments)]
pub(super) fn prepare<R: Fn()>(
    tc: &NativeToolchain, exe: &Path, ctx: &Ctx<'_, R>, dir: &Path, sources: &[PathBuf], read: &str, top: &str,
    mapper: &str,
) -> Result<Plan, Stop> {
    let look = scan(sources, &[&dir.join("src"), &dir.join("fw"), dir]);
    if !look.floats {
        return Ok(Plan::default());
    }
    // Yosys keeps a constant 'z' out of a latch, and gives a constant on a net priority over the other drivers. Buffers
    // for the plain assignments keep every net and its start value apart.
    let proc = processes(mapper);
    let latches = proc == "proc";
    let elaborate = if latches { format!("insbuf; write_rtlil {LATCH_FILE}") } else { "insbuf".into() };
    let first = format!("{read}; {top}; {elaborate}");
    let run = |read: &str, options: &str| -> Result<Option<Value>, Stop> {
        let script = format!(
            "{read}; {proc}{options}; setattr -mod -unset keep_hierarchy; setattr -unset keep_hierarchy; flatten; \
             write_json {DESIGN_FILE}"
        );
        let mut cmd = objective::synthesis_command(tc, exe, dir);
        cmd.args(["-q", "-p", &script]);
        let result = ctx.run(cmd, None)?;
        let _ = fs::write(dir.join(LOG_FILE), &result.output);
        Ok(if result.success() { read_netlist(&dir.join(DESIGN_FILE)).ok() } else { None })
    };
    let mut netlist = run(&first, "")?;
    let top_of = |n: &Option<Value>| n.as_ref().and_then(top_module);
    if let (Some(n), Some(name)) = (&netlist, top_of(&netlist)) {
        let module = &n["modules"][&name];
        let norom = if stores_z(module) { " -norom" } else { "" };
        let latch = cells(module).any(|(_, c)| c["type"].as_str().is_some_and(|t| t.contains("latch")));
        let text = if latch { fs::read_to_string(dir.join(LATCH_FILE)).ok() } else { None };
        if let Some(text) = text.as_deref().and_then(cut_latch_constants) {
            fs::write(dir.join(LATCH_FILE), text)
                .map_err(|e| Stop::Refused(format!("Cannot write {LATCH_FILE}: {e}")))?;
            netlist = run(&format!("read_rtlil {LATCH_FILE}"), norom)?;
            if let (Some(name), Some(n)) = (top_of(&netlist), &mut netlist) {
                restore_constants(&mut n["modules"][&name]);
            }
        } else if !norom.is_empty() {
            netlist = run(&first, norom)?;
        }
    }
    let _ = fs::remove_file(dir.join(LATCH_FILE));
    let (Some(name), Some(mut netlist)) = (top_of(&netlist), netlist) else {
        // The mapping script reads the same sources and reports the same error. If it passes after all, the
        // simulation check still compares every floating output.
        return Ok(Plan {
            floating: Floating { strict: true, ..Default::default() },
            notes: vec![format!("Could not analyze tri-state logic before synthesis. See {LOG_FILE}.")],
            ..Default::default()
        });
    };
    if !look.notif0.is_empty() && has_notif(&netlist["modules"][&name], &name, &look.notif0) {
        return Err(Stop::Refused(
            "Synthesis inverts the enable of a notif0 gate. Write it as 'assign y = enable ? 1'bz : ~a;'.".into()
        ));
    }
    // `tribuf` runs before the last flattening, and this mapper does not run it at all.
    let always = look.keeps_hierarchy || mapper.contains("qlf_k6n10f");
    let found = rewrite(&mut netlist["modules"][&name], always).map_err(Stop::Refused)?;
    for note in &found.notes {
        ctx.log(format!("Tri-state: {note}"));
    }
    let mut read = None;
    if found.changed {
        let bytes = serde_json::to_vec(&netlist).map_err(|e| Stop::Refused(e.to_string()))?;
        fs::write(dir.join(DESIGN_FILE), bytes)
            .map_err(|e| Stop::Refused(format!("Cannot write {DESIGN_FILE}: {e}")))?;
        let pins = match found.rewritten {
            0 => "No output floats, so the design needs only ordinary logic.".into(),
            1 => "1 pin needs a separate value and enable.".into(),
            n => format!("{n} pins need a separate value and enable."),
        };
        ctx.log(format!("Tri-state: {pins} Synthesis reads {DESIGN_FILE}."));
        // This removes the buffers.
        read = Some(format!("read_json {DESIGN_FILE}; clean"));
    } else {
        let _ = fs::remove_file(dir.join(DESIGN_FILE));
    }
    Ok(Plan { read, notes: found.notes, floating: Floating { strict: true, undriven: found.undriven } })
}

// ---- 4. the simulation check

/// Yosys declares a bidirectional port that a register always drives as `inout io; reg io;`, which is not valid Verilog.
/// Gives the register its own name. None if there is no such port. Yosys ends its lines with CR LF on Windows.
pub(super) fn separate_registers(netlist: &str) -> Option<String> {
    let word = |b: u8| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'$');
    let source = netlist.replace("\r\n", "\n");
    let netlist = source.as_str();
    let mut text = std::borrow::Cow::Borrowed(netlist);
    for (at, _) in netlist.match_indices("\n  inout ") {
        let mut lines = netlist[at + 1..].split('\n');
        let port = lines.next()?.strip_prefix("  inout ")?.strip_suffix(';')?;
        let Some(start) = lines.next()?.strip_prefix("  reg ").and_then(|l| l.strip_prefix(port)) else { continue };
        let name = port.rsplit(' ').next()?;
        if !start.starts_with([' ', ';']) || !name.bytes().all(word) {
            continue;
        }
        let range = port.strip_suffix(name)?;
        let mut register = format!("{name}_reg");
        while text.contains(&register) {
            register.push('_');
        }
        let old = format!("\n  inout {port};\n  reg {port}{start}\n");
        let (before, after) = text.split_once(&old)?;
        let mut new = format!("{before}\n  inout {port};\n  wire {port};\n  reg {range}{register}{start}\n  assign {name} = {register};\n");
        let mut rest = after;
        while let Some(i) = rest.find(name) {
            let end = i + name.len();
            // Not a part of another name and not the port of a cell.
            let alone = !rest[..i].bytes().last().is_some_and(|b| word(b) || matches!(b, b'.' | b'\\'))
                && !rest[end..].bytes().next().is_some_and(word);
            new.push_str(&rest[..i]);
            new.push_str(if alone { &register } else { name });
            rest = &rest[end..];
        }
        new.push_str(rest);
        text = new.into();
    }
    if let std::borrow::Cow::Owned(text) = text { Some(text) } else { None }
}

// ---- 5. the formal check

/// Another folder with the two netlists of the formal check, in which plain logic levels replace every floating pin.
pub(super) struct Separate {
    pub dir: PathBuf,
    pub post: String,
}

impl Separate {
    pub(super) fn describe(&self, line: &mut String) {
        line.push_str(", including the value and enable of tri-state pins");
    }
}

impl Drop for Separate {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

/// A pad cell: what it drives, when it drives, and the pin that reads the pad.
struct Pad {
    cell: String,
    value: Bit,
    enable: Bit,
    read: Option<Vec<Bit>>,
}

/// The pads of a synthesized or a routed netlist by package pin. None if a pad has a mode that is not known here.
/// The modes match the simulation models of the same cells.
fn pads(n: &mut Netlist) -> Option<HashMap<Bit, Pad>> {
    // The value or the enable: a constant, or a pin that can be active low.
    enum Level {
        Fixed(Bit),
        Pin(&'static str, bool),
    }
    use Level::*;
    let mut found = Vec::new();
    for (name, c) in cells(n.module) {
        let parameter = |p: &str| c["parameters"][p].as_str().map(str::trim_end);
        let has = |p: &str| c["connections"].get(p).is_some();
        // Nexus pads select a constant, the pin or its inverse.
        let mux = |p: &str, pin| match parameter(p) {
            Some("0") => Fixed(0),
            Some("1") => Fixed(1),
            Some("INV") => Pin(pin, true),
            _ => Pin(pin, false),
        };
        let (pad, value, enable, read) = match c["type"].as_str()? {
            "$_TBUF_" => ("Y", Pin("A", false), Pin("E", false), None),
            "OBZ" | "OBUFT" => ("O", Pin("I", false), Pin("T", true), None),
            "TBUF" => ("O", Pin("I", false), Pin("OEN", true), None),
            "BB" => ("B", Pin("I", false), Pin("T", true), Some("O")),
            "CC_TOBUF" => ("O", Pin("A", false), Pin("T", true), None),
            "CC_IOBUF" => ("IO", Pin("A", false), Pin("T", true), Some("Y")),
            "MISTRAL_IO" => ("PAD", Pin("I", false), Pin("OE", false), Some("O")),
            "IOBUF" => ("IO", Pin("I", false), Pin(if has("OEN") { "OEN" } else { "T" }, true), Some("O")),
            "SB_IO" => {
                let mode = parameter("PIN_TYPE")?;
                let enable = match mode.get(mode.len().checked_sub(6)?..)? {
                    "000001" => Fixed(0),
                    "011001" => Fixed(1),
                    "101001" => Pin("OUTPUT_ENABLE", false),
                    _ => return None,
                };
                if !bits(&c["connections"]["D_IN_1"]).is_empty() {
                    return None;
                }
                ("PACKAGE_PIN", Pin("D_OUT_0", false), enable, Some("D_IN_0"))
            }
            "TRELLIS_IO" => {
                let enable = match parameter("DIR")? {
                    "INPUT" => Fixed(0),
                    // A pad drives if its T is open.
                    "OUTPUT" if bits(&c["connections"]["T"]).is_empty() => Fixed(1),
                    "OUTPUT" | "BIDIR" => Pin("T", true),
                    _ => return None,
                };
                ("B", Pin("I", false), enable, Some("O"))
            }
            "SEIO33_CORE" | "SEIO18_CORE" | "DIFFIO18_CORE" => {
                let enable = match mux("TMUX", "T") {
                    Fixed(off) => Fixed(1 - off),
                    Pin(pin, low) => Pin(pin, !low),
                };
                ("B", mux("IMUX", "I"), enable, Some("O"))
            }
            _ => continue,
        };
        let one = |p: &str| match bits(&c["connections"][p])[..] {
            [b] => Some(b),
            _ => None,
        };
        let level = |l: Level| match l {
            Fixed(b) => Some((b, false)),
            Pin(p, low) => Some((one(p)?, low)),
        };
        let enable = level(enable)?;
        // A pad that never drives has no value.
        let value = if enable == (0, false) { (0, false) } else { level(value)? };
        found.push((one(pad)?, name.clone(), value, enable, read.map(|r| bits(&c["connections"][r]))));
    }
    let mut pads = HashMap::new();
    for (pin, cell, value, enable, read) in found {
        let mut level = |(b, low): (Bit, bool)| match b {
            0 | 1 if low => 1 - b,
            _ if low => n.gate("$not", &[("A", &[b])], json!({
                "A_SIGNED": constant(0), "A_WIDTH": constant(1), "Y_WIDTH": constant(1)
            })),
            _ => b,
        };
        let pad = Pad { cell, value: level(value), enable: level(enable), read };
        if pads.insert(pin, pad).is_some() {
            return None;
        }
    }
    Some(pads)
}

/// Port bits that can float. An output that repeats a bidirectional pin only reads it.
fn floating_ports(n: &Netlist, pads: &HashMap<Bit, Pad>) -> BTreeSet<(String, usize)> {
    n.pins.iter()
        .flat_map(|(b, ports)| ports.iter().map(move |p| (b, p)))
        .filter(|(b, (port, _))| {
            let both = n.module["ports"][port]["direction"] == "inout";
            both || (!n.bidirectional.contains(b) && pads.get(b).is_some_and(|p| p.enable != 1))
        })
        .map(|(_, p)| p.clone())
        .collect()
}

/// Replaces a floating pin by two outputs, `enable` and `enable & value`, which describe it completely. A
/// bidirectional pin also becomes a free input, the same one in both netlists.
fn expose(n: &mut Netlist, pads: &mut HashMap<Bit, Pad>, ports: &BTreeSet<(String, usize)>) -> Option<()> {
    // How many pins of the remaining cells each net has, and how many of them can drive it.
    let pins = |c: &Value| -> Vec<(Bit, bool)> {
        c["connections"].as_object().into_iter().flatten().flat_map(|(p, v)| {
            let drives = c["port_directions"][p.as_str()] != "input";
            bits(v).into_iter().map(move |b| (b, drives))
        }).collect()
    };
    let mut uses: HashMap<Bit, (usize, usize)> = HashMap::new();
    for (b, drives) in cells(n.module).flat_map(|(_, c)| pins(c)) {
        let entry = uses.entry(b).or_default();
        *entry = (entry.0 + 1, entry.1 + usize::from(drives));
    }
    for (k, (port, i)) in ports.iter().enumerate() {
        let pin = bit(&n.module["ports"][port]["bits"][*i]);
        let both = n.module["ports"][port]["direction"] != "output";
        let (value, enable, level) = match pads.remove(&pin) {
            Some(pad) => {
                for (b, drives) in pins(&n.module["cells"].as_object_mut()?.remove(&pad.cell)?) {
                    let entry = uses.get_mut(&b)?;
                    *entry = (entry.0 - 1, entry.1 - usize::from(drives));
                }
                let used = |b: &Bit| net(b) && uses.get(b).is_some_and(|u| u.0 > 0);
                let level = match pad.read.as_deref() {
                    None => pin,
                    // Only the pad itself may touch the pin.
                    _ if used(&pin) => return None,
                    Some([]) => n.fresh(),
                    Some([read]) => *read,
                    _ => return None,
                };
                // Logic must not read an output pin, because the check has no level for it.
                if !both && used(&level) {
                    return None;
                }
                (pad.value, pad.enable, level)
            }
            None if !both => (pin, 1, pin),
            // Nothing drives this bit of a bidirectional port.
            None if uses.get(&pin).is_none_or(|u| u.1 == 0) => (0, 0, pin),
            None => return None,
        };
        let widths = json!({"A_SIGNED": constant(0), "B_SIGNED": constant(0),
            "A_WIDTH": constant(1), "B_WIDTH": constant(1), "Y_WIDTH": constant(1)});
        let shown = match enable {
            0 => 0,
            1 => value,
            _ => n.gate("$and", &[("A", &[value]), ("B", &[enable])], widths),
        };
        let mut outputs = vec![("enable", enable)];
        if both {
            outputs.push(("value", shown));
        }
        n.rewire(port, *i, if both { level } else { shown });
        for (what, b) in outputs {
            let name = format!("tristate_{k}_{what}");
            if n.module["ports"].get(&name).is_some() || n.module["netnames"].get(&name).is_some() {
                return None;
            }
            n.module["ports"][name] = json!({"direction": "output", "bits": [wire(b)]});
        }
    }
    for (port, _) in ports {
        let direction = &mut n.module["ports"][port]["direction"];
        if *direction == "inout" {
            *direction = json!("input");
        }
    }
    Some(())
}

/// Prepares the formal check of a design with floating pins. The proof tools know only 0 and 1, so the value and the
/// enable of each pin become separate outputs. None if a pad is not known, and then the check reports no verdict.
pub(super) fn separate(out: &Path, top: &str, lib: &str, post: &str) -> Option<Separate> {
    let mut gold: Value = serde_json::from_slice(&fs::read(out.join("synth_formal.json")).ok()?).ok()?;
    let mut gate: Value = serde_json::from_str(post).ok()?;
    let routed = top_module(&gate).unwrap_or_else(|| "top".into());
    {
        let mut a = Netlist::new(gold["modules"].get_mut(top)?);
        let mut b = Netlist::new(gate["modules"].get_mut(&routed)?);
        let (mut left, mut right) = (pads(&mut a)?, pads(&mut b)?);
        let mut ports = floating_ports(&a, &left);
        ports.extend(floating_ports(&b, &right));
        if ports.is_empty() {
            return None;
        }
        expose(&mut a, &mut left, &ports)?;
        expose(&mut b, &mut right, &ports)?;
    }
    let result = Separate { dir: out.join("tristate_proof"), post: serde_json::to_string(&gate).ok()? };
    fs::create_dir_all(&result.dir).ok()?;
    fs::write(result.dir.join("synth_formal.json"), serde_json::to_vec(&gold).ok()?).ok()?;
    fs::write(result.dir.join("post_route.json"), &result.post).ok()?;
    // The cell models that lie next to the netlists.
    for model in lib.split([' ', ';']).filter(|w| w.ends_with(".v") && !w.starts_with("+/")) {
        fs::copy(out.join(model), result.dir.join(model)).ok()?;
    }
    Some(result)
}

#[cfg(test)]
#[path = "tristate/tests.rs"]
mod tests;
