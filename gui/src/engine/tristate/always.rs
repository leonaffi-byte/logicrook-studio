// SPDX-License-Identifier: MPL-2.0
//! Proves that an enable is always on, by trying every value of the few nets that it depends on. A bus with one driver
//! per state never floats, so a register that stores it needs no second register and its pin needs no buffer.
use super::*;

/// More nets than this would take too long to try. The proof then gives up, which only costs a register.
const LEAVES: usize = 12;
const NODES: usize = 3000;

enum Op {
    All,
    Any,
    Odd,
    /// Pairs of nets that must be equal.
    Equal,
    /// The default, then a value and its select for each arm.
    Choose,
}

struct Node {
    op: Op,
    inputs: Vec<Bit>,
    invert: bool,
}

/// What drives output bit `i` of a cell. None for a cell that is not known here or that has an undefined input.
fn node(cell: &Value, i: usize) -> Option<Node> {
    let kind = cell["type"].as_str()?;
    let pin = |p: &str| bits(&cell["connections"][p]);
    let signed = |p: &str| cell["parameters"][p].as_str().is_some_and(|v| v.ends_with('1'));
    let (a, b) = (pin("A"), pin("B"));
    let both = signed("A_SIGNED") && (b.is_empty() || signed("B_SIGNED"));
    let at = |v: &[Bit], i: usize| v.get(i).copied().unwrap_or(if both { v.last().copied().unwrap_or(0) } else { 0 });
    let invert = matches!(kind, "$not" | "$xnor" | "$logic_not" | "$ne");
    let (op, inputs) = match kind {
        "$_BUF_" | "$buf" | "$pos" | "$not" => (Op::All, vec![at(&a, i)]),
        "$and" => (Op::All, vec![at(&a, i), at(&b, i)]),
        "$or" => (Op::Any, vec![at(&a, i), at(&b, i)]),
        "$xor" | "$xnor" => (Op::Odd, vec![at(&a, i), at(&b, i)]),
        "$mux" | "$pmux" => {
            let (s, width) = (pin("S"), a.len());
            let arms = s.iter().enumerate().flat_map(|(k, s)| [b[i + k * width], *s]);
            (Op::Choose, std::iter::once(a[i]).chain(arms).collect())
        }
        // The rest gives one bit. Any wider output is filled with zeros.
        "$reduce_and" | "$reduce_or" | "$reduce_bool" | "$reduce_xor" | "$logic_not" | "$logic_or" | "$logic_and" | "$eq"
        | "$ne" if i > 0 => return Some(Node { op: Op::Any, inputs: Vec::new(), invert: false }),
        "$reduce_and" => (Op::All, a),
        "$reduce_or" | "$reduce_bool" | "$logic_not" => (Op::Any, a),
        "$reduce_xor" => (Op::Odd, a),
        "$logic_or" => (Op::Any, [a, b].concat()),
        "$logic_and" if a.len() == 1 && b.len() == 1 => (Op::All, [a, b].concat()),
        "$eq" | "$ne" => (Op::Equal, (0..a.len().max(b.len())).flat_map(|k| [at(&a, k), at(&b, k)]).collect()),
        _ => return None,
    };
    (!inputs.iter().any(|b| matches!(*b, X | Z))).then_some(Node { op, inputs, invert })
}

impl Netlist<'_> {
    pub(super) fn always(&mut self, on: Bit) -> bool {
        self.holds(on, 1)
    }

    /// Whether `on` is 1 in every state in which `when` is 1.
    pub(super) fn holds(&mut self, on: Bit, when: Bit) -> bool {
        if on == 1 || when == 0 {
            return true;
        }
        if !net(&on) {
            return false;
        }
        if let Some(&known) = self.proven.get(&(on, when)) {
            return known;
        }
        if self.logic.is_none() {
            let mut logic = HashMap::new();
            for (name, cell) in cells(self.module).filter(|(_, c)| node(c, 0).is_some()) {
                logic.extend(bits(&cell["connections"]["Y"]).into_iter().enumerate().map(|(i, y)| (y, (name.clone(), i))));
            }
            self.logic = Some(logic);
        }
        // Wide logic behind the selects can hide a simple `s` and `not s`, so try again without looking into it.
        let result = [true, false].into_iter().any(|deep| self.try_all(on, when, deep) == Some(true));
        self.proven.insert((on, when), result);
        result
    }

    fn driver(&self, b: Bit, deep: bool) -> Option<Node> {
        let gate = &self.module["cells"][gate_name(b)];
        if !gate.is_null() {
            return node(gate, 0);
        }
        // Several drivers on one net are no function of their inputs, and a pin has a level from outside.
        if self.bidirectional.contains(&b) || self.unknown.contains(&b) {
            return None;
        }
        let (name, i) = self.logic.as_ref()?.get(&b).filter(|_| self.drivers.get(&b).is_none_or(|d| d.len() == 1))?;
        let cell = &self.module["cells"][name];
        (deep || matches!(cell["type"].as_str(), Some("$not" | "$logic_not" | "$_BUF_"))).then(|| node(cell, *i)).flatten()
    }

    /// None if there are too many nets to try.
    fn try_all(&self, on: Bit, when: Bit, deep: bool) -> Option<bool> {
        // Slots 0 and 1 hold the constants, then come the free nets and the nodes, each after its inputs.
        let mut slot = HashMap::from([(0, 0), (1, 1)]);
        let (mut free, mut order, mut open) = (Vec::new(), Vec::new(), HashMap::new());
        let mut stack = vec![(on, false), (when, false)];
        while let Some((b, ready)) = stack.pop() {
            if ready {
                slot.insert(b, 2 + LEAVES + order.len());
                order.push(open.remove(&b)?);
            } else if slot.contains_key(&b) {
                continue;
            } else if open.contains_key(&b) {
                return None;
            } else if let Some(node) = self.driver(b, deep) {
                stack.push((b, true));
                stack.extend(node.inputs.iter().map(|b| (*b, false)));
                open.insert(b, node);
            } else {
                slot.insert(b, 2 + free.len());
                free.push(b);
            }
            if free.len() > LEAVES || order.len() + open.len() > NODES {
                return None;
            }
        }
        let nodes: Vec<(Node, Vec<usize>)> =
            order.into_iter().map(|n: Node| { let inputs = n.inputs.iter().map(|b| slot[b]).collect(); (n, inputs) }).collect();
        // Each word holds 64 states.
        const FAST: [u64; 6] = [
            0xaaaa_aaaa_aaaa_aaaa, 0xcccc_cccc_cccc_cccc, 0xf0f0_f0f0_f0f0_f0f0, 0xff00_ff00_ff00_ff00,
            0xffff_0000_ffff_0000, 0xffff_ffff_0000_0000,
        ];
        let mut level = vec![0u64; 2 + LEAVES + nodes.len()];
        level[1] = !0;
        for word in 0..1u64 << free.len().saturating_sub(6) {
            for k in 0..free.len() {
                level[2 + k] = if k < 6 { FAST[k] } else if word >> (k - 6) & 1 == 1 { !0 } else { 0 };
            }
            for (k, (node, inputs)) in nodes.iter().enumerate() {
                let v = inputs.iter().map(|i| level[*i]);
                let result = match node.op {
                    Op::All => v.fold(!0, |x, y| x & y),
                    Op::Any => v.fold(0, |x, y| x | y),
                    Op::Odd => v.fold(0, |x, y| x ^ y),
                    Op::Equal => inputs.chunks(2).fold(!0, |x, p| x & !(level[p[0]] ^ level[p[1]])),
                    Op::Choose => {
                        let arms = || inputs[1..].chunks(2).map(|p| (level[p[0]], level[p[1]]));
                        let none = !arms().fold(0, |x, (_, s)| x | s);
                        arms().fold(level[inputs[0]] & none, |x, (d, s)| x | (d & s))
                    }
                };
                level[2 + LEAVES + k] = if node.invert { !result } else { result };
            }
            if !level[slot[&on]] & level[slot[&when]] != 0 {
                return Some(false);
            }
        }
        Some(true)
    }
}
