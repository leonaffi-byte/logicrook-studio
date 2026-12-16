// SPDX-License-Identifier: MPL-2.0
//! Share XOR terms across wide parity equations (e.g. parallel CRCs).
//! Only private, exclusively parity-driven intermediates are disposable.
//! A plan that exceeds its search budget or doesn't save LUTs is discarded.
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};

pub(super) type Wire = u64;

#[derive(Clone, Debug, PartialEq)]
pub(super) struct Lut {
    pub(super) name: String,
    pub(super) pins: Vec<Wire>,
    pub(super) init: u64,
}

mod basis;

const WIDTH: usize = 6;
const MAX_ROWS: usize = 1024;
const MAX_WORK: usize = 25_000_000;

fn parity(n: usize, phase: bool) -> u64 {
    let mut init = 0;
    for i in 0..1u64 << n {
        init |= ((i.count_ones() as u64 ^ phase as u64) & 1) << i;
    }
    init
}

#[derive(Default, Clone, Debug, PartialEq)]
struct Expression {
    pins: BTreeSet<Wire>,
    phase: bool,
}

// Compute the exact expression over GF(2), cancelling repeated variables.
// A cycle, excessive depth, or a very wide cone vetoes the whole plan.
fn expand(
    output: Wire,
    luts: &BTreeMap<Wire, &Lut>,
    cache: &mut HashMap<Wire, Expression>,
    depth: usize,
) -> Option<Expression> {
    if let Some(value) = cache.get(&output) {
        return Some(value.clone());
    }
    if depth > 32 {
        return None;
    }
    let lut = luts.get(&output)?;
    let mut result = Expression {
        phase: lut.init & 1 != 0,
        ..Default::default()
    };
    for &pin in &lut.pins {
        if !luts.contains_key(&pin) {
            if !result.pins.insert(pin) {
                result.pins.remove(&pin);
            }
        } else {
            let other = expand(pin, luts, cache, depth + 1)?;
            result.phase ^= other.phase;
            result.pins = result
                .pins
                .symmetric_difference(&other.pins)
                .copied()
                .collect();
        }
        if result.pins.len() > WIDTH * WIDTH {
            return None;
        }
    }
    cache.insert(output, result.clone());
    Some(result)
}

struct Row {
    output: Wire,
    base: Expression,
    terms: Vec<Wire>,
}

impl Row {
    fn width(&self) -> usize {
        self.base.pins.len() + self.terms.len()
    }
    fn needs_term(&self) -> bool {
        self.width() > WIDTH && (2..=4 * WIDTH).contains(&self.base.pins.len())
    }
    fn take(&mut self, group: &[Wire], term: Wire) {
        for p in group {
            self.base.pins.remove(p);
        }
        self.terms.push(term);
    }
}

// Choose the intersection that saves the most input pins across rows
// that still need another level. Break ties in wire order, deterministically.
fn candidate(rows: &[Row], budget: &mut usize) -> Option<Option<Vec<Wire>>> {
    let mut occurrences: HashMap<Wire, Vec<usize>> = HashMap::new();
    for (i, row) in rows.iter().enumerate() {
        for &pin in &row.base.pins {
            occurrences.entry(pin).or_default().push(i);
        }
    }
    let mut seen = HashSet::new();
    let mut best = None;
    let mut score = (0, 0, 0);
    // Build all intersections for one row from its pin lists. Unrelated
    // equations (e.g. other lanes) cost no tree walks or allocations.
    // The pins are ordered, so keeping the first WIDTH matches preserves
    // the LUT cut. Visit rows in the original order to resolve equal scores.
    let mut shared = vec![[0; WIDTH]; rows.len()];
    let mut lengths = vec![0; rows.len()];
    for (i, row) in rows.iter().enumerate().filter(|(_, r)| r.needs_term()) {
        *budget = budget.checked_sub(rows.len())?;
        lengths.fill(0);
        for &pin in &row.base.pins {
            for &j in &occurrences[&pin] {
                if i != j && lengths[j] < WIDTH {
                    shared[j][lengths[j]] = pin;
                    lengths[j] += 1;
                }
            }
        }
        for (pins, &len) in shared.iter().zip(&lengths) {
            let group = &pins[..len];
            if len < 2 || !seen.insert(group.to_vec()) {
                continue;
            }
            if seen.len() > 8192 {
                return None;
            }
            let indices = group
                .iter()
                .map(|w| &occurrences[w])
                .min_by_key(|a| a.len())?;
            *budget = budget.checked_sub(indices.len())?;
            let (mut needy, mut uses) = (0, 0);
            for &index in indices {
                let r = &rows[index];
                if group.iter().all(|p| r.base.pins.contains(p)) {
                    uses += 1;
                    needy += usize::from(r.needs_term());
                }
            }
            let rank = (group.len() * needy, WIDTH - group.len(), uses);
            if rank > score {
                score = rank;
                best = Some(group.to_vec());
            }
        }
    }
    Some(best)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn indexed_intersections_keep_order_and_the_work_limit() {
        let row = |pins: &[Wire]| Row {
            output: 0,
            base: Expression {
                pins: pins.iter().copied().collect(),
                phase: false,
            },
            terms: vec![],
        };
        let rows = [
            row(&[9, 8, 1, 2, 3, 4, 5, 6]),
            row(&[8, 9]),
            row(&[1, 2]),
            row(&[17, 18, 19, 20, 21, 22, 23]),
        ];
        assert_eq!(candidate(&rows, &mut 100), Some(Some(vec![8, 9])));
        assert_eq!(candidate(&rows, &mut 3), None);
        let rows = [row(&[1, 2, 3, 4, 5, 6, 7]), row(&[1, 2, 3, 4, 5, 6, 7, 8])];
        assert_eq!(
            candidate(&rows, &mut 100),
            Some(Some(vec![1, 2, 3, 4, 5, 6]))
        );
    }
}

pub(super) struct Rewrite {
    pub(super) plan: BTreeMap<Wire, Lut>,
    pub(super) dead: HashMap<Wire, String>,
}

/// Only use an existing wire as scratch space when every load is inside
/// the parity network and the caller has checked names and constraints.
pub(super) fn rewrite<const K: usize>(
    input: &BTreeMap<Wire, Lut>,
    disposable: impl Fn(Wire, usize) -> bool,
    for_sites: bool,
) -> Option<Rewrite> {
    if K != 6 && !(K == 4 && for_sites) {
        return None;
    }
    let mut luts = BTreeMap::new();
    let mut internal = HashMap::<Wire, usize>::new();
    for (&w, lut) in input {
        if lut.init == parity(lut.pins.len(), lut.init & 1 != 0) {
            luts.insert(w, lut);
            for &p in &lut.pins {
                *internal.entry(p).or_default() += 1;
            }
        }
    }
    if luts.len() > 4 * MAX_ROWS {
        return None;
    }
    let (mut free, mut outputs) = (Vec::new(), Vec::new());
    for &w in luts.keys() {
        if internal.get(&w).is_some_and(|&n| disposable(w, n)) {
            free.push(w);
        } else {
            outputs.push(w);
        }
    }
    if free.len() < 12 || !(4..=MAX_ROWS).contains(&outputs.len()) {
        return None;
    }
    let mut old = HashMap::new();
    let mut rows = Vec::new();
    for output in outputs {
        let base = expand(output, &luts, &mut old, 0)?;
        if base.pins.is_empty() {
            return None;
        }
        rows.push(Row {
            output,
            base,
            terms: Vec::new(),
        });
    }
    if old.len() != luts.len() || !rows.iter().any(|r| r.width() > K && r.width() <= 4 * K) {
        return None;
    }
    free.reverse();
    let mut terms = BTreeMap::new();
    let mut emit = |group: &Vec<Wire>| -> Option<Wire> {
        if let Some(w) = terms.get(group) {
            return Some(*w);
        }
        let term = free.pop()?;
        terms.insert(group.clone(), term);
        Some(term)
    };
    if for_sites {
        basis::factor::<K>(&mut rows, &mut emit)?;
    } else {
        let mut budget = MAX_WORK;
        while let Some(group) = candidate(&rows, &mut budget)? {
            let term = emit(&group)?;
            for row in &mut rows {
                if group.iter().all(|p| row.base.pins.contains(p)) {
                    row.take(&group, term);
                }
            }
        }
    }
    for row in &mut rows {
        if K == 4 {
            // Reduce the oldest terms first to balance wide XOR trees.
            // A 32-input parity requires three levels of four-input LUTs.
            let mut pins = std::mem::take(&mut row.base.pins)
                .into_iter()
                .chain(row.terms.drain(..))
                .collect::<Vec<_>>();
            let mut start = 0;
            while pins.len() - start > K {
                let mut group = pins[start..start + K].to_vec();
                group.sort_unstable();
                pins.push(emit(&group)?);
                start += K;
            }
            row.terms.extend_from_slice(&pins[start..]);
            row.terms.sort_unstable();
            continue;
        }
        while row.width() > WIDTH {
            let group = row
                .base
                .pins
                .iter()
                .copied()
                .take(WIDTH)
                .collect::<Vec<_>>();
            if group.len() < 2 {
                return None;
            }
            row.take(&group, emit(&group)?);
        }
    }
    if free.is_empty() {
        return None;
    }
    let mut plan = BTreeMap::new();
    for (pins, w) in terms {
        plan.insert(
            w,
            Lut {
                name: luts[&w].name.clone(),
                init: parity(pins.len(), false),
                pins,
            },
        );
    }
    for row in rows {
        let pins: Vec<_> = row.base.pins.into_iter().chain(row.terms).collect();
        plan.insert(
            row.output,
            Lut {
                name: luts[&row.output].name.clone(),
                init: parity(pins.len(), row.base.phase),
                pins,
            },
        );
    }

    // Validate every observable equation independently before changing JSON.
    let planned = plan.iter().map(|(&k, v)| (k, v)).collect();
    let mut verified = HashMap::new();
    for &w in plan.keys() {
        if !internal.get(&w).is_some_and(|&n| disposable(w, n)) {
            if expand(w, &planned, &mut verified, 0)? != old[&w] {
                return None;
            }
        }
    }
    let dead = free
        .into_iter()
        .map(|w| (w, luts[&w].name.clone()))
        .collect();
    Some(Rewrite { plan, dead })
}
