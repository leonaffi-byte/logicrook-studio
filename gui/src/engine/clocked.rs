// SPDX-License-Identifier: MPL-2.0
//! Evaluate a fully initialized single-clock gate model at each sampled edge.
//! The RTL still runs in Icarus. Only accept the flattened Yosys model
//! used to write gate_check.v, with a single direct rising-edge clock.
//! Unknown gate data, multiple drivers, feedback without a register and
//! unrecognized cells must use the full event-driven comparator instead.
use super::{CheckPorts, CHECK_CYCLES, CHECK_WARMUP_CYCLES};
use serde_json::Value;
use std::collections::HashMap;
use std::fmt::Write;
use std::path::Path;

type Bit = usize;
const MAX_BITS: usize = 1 << 20;
const MAX_OPS: usize = 200_000;

fn bit(v: &Value) -> Option<Bit> {
    match v.as_str() {
        Some("0") => Some(0),
        Some("1") => Some(1),
        _ => usize::try_from(v.as_u64()?)
            .ok()
            .filter(|b| (2..MAX_BITS).contains(b)),
    }
}

fn bus(v: &Value) -> Option<Vec<Bit>> {
    v.as_array()?.iter().map(bit).collect()
}

fn binary(s: &str) -> Option<u8> {
    match s {
        "0" => Some(0),
        "1" => Some(1),
        _ => None,
    }
}

fn param(v: &Value) -> Option<usize> {
    let s = v.as_str()?;
    if !s.bytes().all(|x| matches!(x, b'0' | b'1')) {
        return None;
    }
    usize::from_str_radix(s, 2).ok()
}

struct Register {
    q: Bit,
    d: Bit,
    rst: Bit,
    reset_value: u8,
    en: Bit,
}

#[derive(Clone)]
enum Op {
    Mux(Bit, Bit, Bit, Bit),
    Xor(Bit, Bit, Bit),
    Xnor(Bit, Bit, Bit),
    And(Bit, Bit, Bit),
    Or(Bit, Bit, Bit),
    Lut4(Bit, [Bit; 4], u16),
    Word(Box<Word>),
}

#[derive(Clone)]
struct Word {
    a: Vec<Bit>,
    b: Vec<Bit>,
    y: Vec<Bit>,
    multiply: bool,
    signed: bool,
}

impl Word {
    fn eval(&self, bits: &mut [u8]) {
        let load = |bus: &[Bit]| {
            // Extend from the actual operand width before truncating to Y.
            let sign = self.signed && bits[bus[bus.len() - 1]] == 1;
            bus.iter()
                .rev()
                .fold(if sign { u64::MAX } else { 0 }, |v, &i| {
                    (v << 1) | u64::from(bits[i])
                })
        };
        let (a, b) = (load(&self.a), load(&self.b));
        let word = if self.multiply {
            a.wrapping_mul(b)
        } else {
            a.wrapping_add(b)
        };
        for (i, &pin) in self.y.iter().enumerate() {
            bits[pin] = ((word >> i) & 1) as u8;
        }
    }
}

/// Each node emits all its outputs together. Reject a cycle even when
/// individual lanes might be independent in a more detailed graph.
struct Node {
    inputs: Vec<Bit>,
    ops: Vec<Op>,
}

#[derive(Default)]
struct Builder {
    drivers: HashMap<Bit, Option<usize>>,
    registers: Vec<Register>,
    nodes: Vec<Node>,
    op_count: usize,
    async_reset: Option<(Bit, u8)>,
    async_bits: usize,
}

impl Builder {
    fn drive(&mut self, bits: &[Bit], producer: Option<usize>) -> Option<()> {
        for &pin in bits {
            if pin < 2 || self.drivers.insert(pin, producer).is_some() {
                return None;
            }
        }
        Some(())
    }

    fn cell(&mut self, c: &Value, clk: Bit) -> Option<()> {
        let kind = c["type"].as_str()?;
        let con = c["connections"].as_object()?;
        let p = &c["parameters"];
        let single = |key: &str| {
            let [v] = con.get(key)?.as_array()?.as_slice() else {
                return None;
            };
            bit(v)
        };
        if matches!(
            kind,
            "$dff" | "$sdff" | "$dffe" | "$sdffe" | "$adff" | "$adffe"
        ) {
            let asynchronous = kind.starts_with("$a");
            let reset = asynchronous || kind.starts_with("$s");
            let enable = kind.ends_with('e');
            let width = param(&p["WIDTH"])?;
            let q = bus(con.get("Q")?)?;
            let d = bus(con.get("D")?)?;
            if con.len() != 3 + usize::from(reset) + usize::from(enable)
                || width == 0
                || q.len() != width
                || d.len() != width
                || single("CLK")? != clk
                || param(&p["CLK_POLARITY"])? != 1
                || (reset && !asynchronous && param(&p["SRST_POLARITY"])? != 1)
                || (enable && param(&p["EN_POLARITY"])? != 1)
            {
                return None;
            }
            let (rst, values) = if asynchronous {
                let pin = single("ARST")?;
                let level = u8::try_from(param(&p["ARST_POLARITY"])?).ok()?;
                if level > 1 || self.async_reset.is_some_and(|other| other != (pin, level)) {
                    return None;
                }
                self.async_reset = Some((pin, level));
                self.async_bits += width;
                (pin, p["ARST_VALUE"].as_str()?)
            } else if reset {
                (single("SRST")?, p["SRST_VALUE"].as_str()?)
            } else {
                (0, "")
            };
            let en = if enable { single("EN")? } else { 1 };
            if reset && values.len() != width {
                return None;
            }
            self.drive(&q, None)?;
            for i in 0..width {
                let reset_value = if reset {
                    binary(values.get(width - 1 - i..width - i)?)?
                } else {
                    0
                };
                self.registers.push(Register {
                    q: q[i],
                    d: d[i],
                    rst,
                    reset_value,
                    en,
                });
            }
            return Some(());
        }

        let y = bus(con.get("Y")?)?;
        let width = y.len();
        self.op_count += width;
        if width == 0 || width > 64 || self.op_count > MAX_OPS {
            return None;
        }
        self.drive(&y, Some(self.nodes.len()))?;
        let mut inputs = Vec::new();
        let mut ops = Vec::new();
        if kind == "$shiftx" {
            // Only a complete unsigned LUT4. Every binary index is in range,
            // and every table entry must be a literal zero or one.
            if width != 1
                || con.len() != 3
                || param(&p["A_WIDTH"])? != 16
                || param(&p["B_WIDTH"])? != 4
                || param(&p["Y_WIDTH"])? != 1
                || param(&p["A_SIGNED"])? != 0
                || param(&p["B_SIGNED"])? != 0
            {
                return None;
            }
            let table: &[Value; 16] = con.get("A")?.as_array()?.as_slice().try_into().ok()?;
            let mut mask = 0u16;
            for (i, value) in table.iter().enumerate() {
                mask |= u16::from(binary(value.as_str()?)?) << i;
            }
            let address: [Bit; 4] = bus(con.get("B")?)?.try_into().ok()?;
            inputs.extend(address);
            ops.push(Op::Lut4(y[0], address, mask));
        } else if kind == "$eqx" {
            // I/O stubs test a binary signal against a one-bit constant.
            // Reject X/Z on either side, and retain both dependencies.
            if width != 1
                || con.len() != 3
                || param(&p["A_WIDTH"])? != 1
                || param(&p["B_WIDTH"])? != 1
                || param(&p["Y_WIDTH"])? != 1
            {
                return None;
            }
            let (a, b) = (single("A")?, single("B")?);
            inputs.extend([a, b]);
            ops.push(Op::Xnor(y[0], a, b));
        } else if kind == "$pmux" {
            // DSP models often contain a constant one-hot selection. Ignore
            // X only in lanes proved unreachable by the literal selector.
            let s = bus(con.get("S")?)?;
            let table = con.get("B")?.as_array()?;
            if con.len() != 4
                || param(&p["WIDTH"])? != width
                || param(&p["S_WIDTH"])? != s.len()
                || table.len() != width * s.len()
                || con.get("A")?.as_array()?.len() != width
                || s.iter().any(|&v| v > 1)
                || s.iter().filter(|&&v| v == 1).count() != 1
            {
                return None;
            }
            let off = s.iter().position(|&v| v == 1)? * width;
            for i in 0..width {
                let pin = bit(&table[off + i])?;
                ops.push(Op::Xor(y[i], pin, 0));
                inputs.push(pin);
            }
        } else if kind == "$mux" {
            let (a, b, s) = (bus(con.get("A")?)?, bus(con.get("B")?)?, single("S")?);
            if con.len() != 4
                || param(&p["WIDTH"])? != width
                || a.len() != width
                || b.len() != width
            {
                return None;
            }
            for i in 0..width {
                ops.push(Op::Mux(y[i], s, a[i], b[i]));
            }
            inputs.extend(a);
            inputs.extend(b);
            inputs.push(s);
        } else {
            let a = bus(con.get("A")?)?;
            if param(&p["A_WIDTH"])? != a.len() || param(&p["Y_WIDTH"])? != width {
                return None;
            }
            inputs.extend_from_slice(&a);
            if kind == "$not" {
                if con.len() != 2 || a.len() != width {
                    return None;
                }
                for i in 0..width {
                    ops.push(Op::Xor(y[i], a[i], 1));
                }
            } else {
                let b = bus(con.get("B")?)?;
                if con.len() != 3 || param(&p["B_WIDTH"])? != b.len() {
                    return None;
                }
                inputs.extend_from_slice(&b);
                match kind {
                    "$mul" | "$add" => {
                        let signed = param(&p["A_SIGNED"])?;
                        if signed > 1
                            || param(&p["B_SIGNED"])? != signed
                            || !(1..=64).contains(&a.len())
                            || !(1..=64).contains(&b.len())
                        {
                            return None;
                        }
                        ops.push(Op::Word(Box::new(Word {
                            a,
                            b,
                            y,
                            multiply: kind == "$mul",
                            signed: signed == 1,
                        })));
                    }
                    _ if a.len() == width && b.len() == width => {
                        for i in 0..width {
                            ops.push(match kind {
                                "$xor" => Op::Xor(y[i], a[i], b[i]),
                                "$xnor" => Op::Xnor(y[i], a[i], b[i]),
                                "$and" => Op::And(y[i], a[i], b[i]),
                                "$or" => Op::Or(y[i], a[i], b[i]),
                                _ => return None,
                            });
                        }
                    }
                    _ => return None,
                }
            }
        }
        self.nodes.push(Node { inputs, ops });
        Some(())
    }

    fn schedule(self, clk: Bit, outputs: &[(String, Vec<Bit>)]) -> Option<Schedule> {
        let source = |i: Bit| {
            if i < 2 {
                Some(None)
            } else if i == clk {
                None
            } else {
                self.drivers.get(&i).copied()
            }
        };
        for reg in &self.registers {
            for pin in [reg.d, reg.en, reg.rst] {
                source(pin)?;
            }
        }
        // Data and enables sample the old state. Only gates feeding outputs
        // need a second evaluation after the simultaneous state update.
        let mut resample = vec![false; self.nodes.len()];
        let mut pending: Vec<_> = outputs
            .iter()
            .flat_map(|(_, pins)| pins.iter().copied())
            .collect();
        while let Some(pin) = pending.pop() {
            if let Some(i) = source(pin)? {
                if !resample[i] {
                    resample[i] = true;
                    pending.extend_from_slice(&self.nodes[i].inputs);
                }
            }
        }
        let mut nodes = self.nodes;
        let mut sinks = vec![Vec::new(); nodes.len()];
        let mut deps = vec![0usize; nodes.len()];
        let mut ready = Vec::new();
        for (i, node) in nodes.iter().enumerate() {
            for &pin in &node.inputs {
                if let Some(driver) = source(pin)? {
                    sinks[driver].push(i);
                    deps[i] += 1;
                }
            }
            if deps[i] == 0 {
                ready.push(i);
            }
        }
        let mut ops = Vec::with_capacity(self.op_count);
        let mut settle = Vec::new();
        while let Some(i) = ready.pop() {
            if resample[i] {
                settle.extend_from_slice(&nodes[i].ops);
            }
            ops.append(&mut nodes[i].ops);
            for &j in &sinks[i] {
                deps[j] -= 1;
                if deps[j] == 0 {
                    ready.push(j);
                }
            }
        }
        if deps.iter().any(|&n| n != 0) {
            return None;
        }
        Some(Schedule {
            ops,
            settle,
            registers: self.registers,
        })
    }
}

struct Schedule {
    ops: Vec<Op>,
    settle: Vec<Op>,
    registers: Vec<Register>,
}

pub(super) struct Model {
    bits: Vec<u8>,
    inputs: Vec<Bit>,
    clock: Bit,
    outputs: Vec<(String, Vec<Bit>)>,
    schedule: Schedule,
    async_reset: Option<(Bit, u8)>,
    next: Vec<u8>,
    start: u32,
    floating: super::tristate::Floating,
}

impl Model {
    pub(super) fn load(
        file: &Path,
        name: &str,
        ports: &CheckPorts,
        clk: &str,
        reset_cycles: u32,
    ) -> Option<Self> {
        // Bound the extra work and memory. Larger designs keep Icarus.
        if file.metadata().ok()?.len() > 64 * 1024 * 1024 {
            return None;
        }
        let json: Value = serde_json::from_slice(&std::fs::read(file).ok()?).ok()?;
        let mods = json["modules"].as_object()?;
        // Unused deferred Gowin library declarations are emitted too.
        if mods.iter().any(|(id, v)| {
            id != name
                && !(id.starts_with("$abstract\\")
                    && v["cells"].as_object().is_some_and(|c| c.is_empty()))
        }) {
            return None;
        }
        Self::compile(mods.get(name)?, ports, clk, reset_cycles)
    }

    fn compile(m: &Value, ports: &CheckPorts, clk: &str, reset_cycles: u32) -> Option<Self> {
        let pins = m["ports"].as_object()?;
        if clk.is_empty()
            || ports.outputs.is_empty()
            || !ports.inouts.is_empty()
            || pins.len() != ports.inputs.len() + ports.outputs.len()
            || m.get("memories").is_some()
            || m.get("processes").is_some()
        {
            return None;
        }
        let mut graph = Builder::default();
        let mut inputs = Vec::new();
        let mut outputs = Vec::new();
        let mut clock = None;
        let mut names = std::collections::HashSet::new();
        for (input, list) in [(true, &ports.inputs), (false, &ports.outputs)] {
            for (name, width) in list {
                let p = pins.get(name)?;
                let bits = bus(&p["bits"])?;
                if bits.is_empty()
                    || bits.len() != *width
                    || !names.insert(name)
                    || p["direction"] != if input { "input" } else { "output" }
                {
                    return None;
                }
                if input {
                    graph.drive(&bits, None)?;
                    if name == clk {
                        if bits.len() != 1 {
                            return None;
                        }
                        clock = Some(bits[0]);
                    }
                    // The probe prints a concatenation, most significant bit first.
                    inputs.extend(bits.into_iter().rev());
                } else {
                    outputs.push((name.clone(), bits));
                }
            }
        }
        let clock = clock?;
        for cell in m["cells"].as_object()?.values() {
            graph.cell(cell, clock)?;
        }
        if graph.registers.is_empty() || graph.registers.len() > MAX_OPS {
            return None;
        }
        let mut state = HashMap::new();
        for net in m["netnames"].as_object()?.values() {
            let Some(init) = net["attributes"].get("init") else {
                continue;
            };
            let value = init.as_str()?;
            let bits = bus(&net["bits"])?;
            if bits.len() != value.len() {
                return None;
            }
            for (i, &b) in bits.iter().rev().enumerate() {
                if state.insert(b, binary(value.get(i..i + 1)?)?).is_some() {
                    return None;
                }
            }
        }
        if state.len() != graph.registers.len() {
            return None;
        }
        // A global asynchronous reset held through startup determines all Q
        // values on the first sampled edge. The generated testbench releases
        // it only once, with the clock low. Reject any mixed state, derived
        // reset, mismatched polarity or missing initial reset interval.
        let async_reset = graph.async_reset;
        if let Some((pin, level)) = async_reset {
            if reset_cycles == 0
                || graph.async_bits != graph.registers.len()
                || !ports.inputs.iter().any(|(name, width)| {
                    *width == 1
                        && pins[name]["bits"][0].as_u64() == Some(pin as u64)
                        && super::reset_polarity(name) == Some(level == 1)
                })
            {
                return None;
            }
        }
        let mut bits = vec![0; *graph.drivers.keys().max()? + 1];
        bits[1] = 1;
        for r in &graph.registers {
            bits[r.q] = *state.get(&r.q)?;
        }
        let schedule = graph.schedule(clock, &outputs)?;
        let next = vec![0; schedule.registers.len()];
        Some(Self {
            bits,
            inputs,
            clock,
            outputs,
            schedule,
            async_reset,
            next,
            start: reset_cycles + CHECK_WARMUP_CYCLES,
            floating: ports.floating.clone(),
        })
    }

    fn evaluate(ops: &[Op], b: &mut [u8]) {
        for op in ops {
            match *op {
                Op::Mux(y, s, a, z) => b[y] = b[if b[s] == 1 { z } else { a }],
                Op::Xor(y, a, z) => b[y] = b[a] ^ b[z],
                Op::Xnor(y, a, z) => b[y] = 1 ^ b[a] ^ b[z],
                Op::And(y, a, z) => b[y] = b[a] & b[z],
                Op::Or(y, a, z) => b[y] = b[a] | b[z],
                Op::Lut4(y, [i0, i1, i2, i3], mask) => {
                    let index = b[i0] | (b[i1] << 1) | (b[i2] << 2) | (b[i3] << 3);
                    b[y] = ((mask >> index) & 1) as u8;
                }
                Op::Word(ref w) => w.eval(b),
            }
        }
    }

    fn tick(&mut self, input: &[u8], cycle: u32) -> Option<()> {
        let b = &mut self.bits;
        if input.len() != self.inputs.len() {
            return None;
        }
        for (&i, &v) in self.inputs.iter().zip(input) {
            b[i] = match v {
                b'0' => 0,
                b'1' => 1,
                _ => return None,
            };
        }
        if b[self.clock] != 1 {
            return None;
        }
        let asserted = if let Some((pin, level)) = self.async_reset {
            let in_reset = cycle < self.start - CHECK_WARMUP_CYCLES;
            if (b[pin] == level) != in_reset {
                return None;
            }
            level
        } else {
            1
        };
        Self::evaluate(&self.schedule.ops, b);
        // All flops sample old Q before any Q changes.
        for (r, n) in self.schedule.registers.iter().zip(&mut self.next) {
            *n = if b[r.rst] == asserted {
                r.reset_value
            } else if b[r.en] == 1 {
                b[r.d]
            } else {
                b[r.q]
            };
        }
        for (r, &n) in self.schedule.registers.iter().zip(&self.next) {
            b[r.q] = n;
        }
        Self::evaluate(&self.schedule.settle, b);
        Some(())
    }

    /// Consume all stimulus rows, including reset and warmup. The reference
    /// is always four-state Icarus output. Never classify a partial trace.
    pub(super) fn compare(
        &mut self,
        log: &str,
        mut stopped: impl FnMut() -> bool,
    ) -> Option<String> {
        let mut rows = log.lines();
        let mut report = String::new();
        let (mut unknown, mut compared, mut errors) = (0u64, 0u64, 0u64);
        for cycle in 0..CHECK_CYCLES {
            if stopped() {
                return None;
            }
            let mut fields = rows.next()?.split_ascii_whitespace();
            if fields.next()? != "FFTRACE" || fields.next()?.parse::<u32>().ok()? != cycle {
                return None;
            }
            self.tick(fields.next()?.as_bytes(), cycle)?;
            let mut rtl = fields.next()?.as_bytes();
            if fields.next().is_some() {
                return None;
            }
            for (name, bits) in &self.outputs {
                let sample = rtl.get(..bits.len())?;
                rtl = &rtl[bits.len()..];
                for (i, (&pin, &v)) in bits.iter().zip(sample.iter().rev()).enumerate() {
                    if !matches!(v, b'0' | b'1' | b'x' | b'z') {
                        return None;
                    }
                    if cycle < self.start {
                        continue;
                    }
                    // This model only has levels. A 'z' that the source asks for is a difference.
                    if v == b'x' || (v == b'z' && !self.floating.compared(name, i)) {
                        unknown += 1;
                        continue;
                    }
                    compared += 1;
                    if v == b'z' || self.bits[pin] != v - b'0' {
                        errors += 1;
                        if errors <= 5 {
                            writeln!(
                                report,
                                "MISMATCH cycle {cycle}: {name}[{i}] RTL={} post-route={}",
                                char::from(v),
                                self.bits[pin]
                            )
                            .ok()?;
                        }
                    }
                }
            }
            if !rtl.is_empty() {
                return None;
            }
        }
        if rows.next()? != "FFTRACE DONE"
            || rows.any(|l| !l.contains("$finish called at") || l.contains("FFTRACE"))
        {
            return None;
        }
        writeln!(report,"CHECK RESULT cycles={CHECK_CYCLES} compared={compared} unknown={unknown} mismatches={errors}").ok()?;
        Some(report)
    }
}

// Most HDL sources need no directives at all. An explicit default net
// type adds no includes, macros or simulation side effects. Reject every
// other directive and all system tasks, even inside comments.
fn supported_source(path: &Path) -> bool {
    if super::plain_check_source(path).unwrap_or(false) {
        return true;
    }
    if !path.metadata().is_ok_and(|m| m.len() <= 8 * 1024 * 1024) {
        return false;
    }
    std::fs::read_to_string(path).is_ok_and(|source| {
        source.lines().all(|line| {
            !line.contains(['$', '`'])
                || matches!(
                    line.trim(),
                    "`default_nettype none" | "`default_nettype wire"
                )
        })
    })
}

pub(super) fn eligible(
    ports: &CheckPorts,
    clk: &str,
    sources: &[std::path::PathBuf],
    bytes: usize,
) -> bool {
    // Skip small models where serialization costs more than event simulation.
    (128 * 1024..=6 * 1024 * 1024).contains(&bytes)
        && std::env::var_os("FPGAFLOW_CHECK_ENGINE").is_none()
        && !clk.is_empty()
        && !ports.outputs.is_empty()
        && ports.inouts.is_empty()
        && ports.inputs.iter().any(|(n, w)| n == clk && *w == 1)
        && !ports
            .inputs
            .iter()
            .any(|(n, _)| super::configuration_input(n))
        && ports
            .inputs
            .iter()
            .chain(&ports.outputs)
            .try_fold(0usize, |sum, (_, width)| sum.checked_add(*width))
            .is_some_and(|n| n <= 4096)
        && !sources.is_empty()
        && sources.iter().all(|p| supported_source(p))
}

#[cfg(test)]
mod tests;
