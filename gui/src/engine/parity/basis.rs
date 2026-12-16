// SPDX-License-Identifier: MPL-2.0
//! Dense XOR equations often contain sets of inputs that always occur
//! together. Encode each set as one column, then search for short sums of
//! columns expressible by individual LUTs. Each output uses one more LUT.
//! The parent pass expands and verifies the result before it can be used.
use super::*;

const MAX_COLUMNS: usize = 8;
const EXTRA_TERMS: usize = 3;

// For each possible XOR of columns, find the smallest subset of terms
// that produces it. A zero entry in the dictionary denotes an unused slot.
fn subsets(dict: &[usize], states: usize) -> Vec<u16> {
    let mut masks = vec![u16::MAX; states];
    masks[0] = 0;
    for (i, &term) in dict.iter().enumerate() {
        if term == 0 {
            continue;
        }
        // Each pair (x, x ^ term) is independent. Reusing a newly
        // improved mask in the reverse direction could only cost more.
        for x in 0..states {
            let prev = masks[x ^ term];
            if prev.count_ones() + 1 < masks[x].count_ones() {
                masks[x] = prev | (1 << i);
            }
        }
    }
    masks
}

fn cost<const WIDTH: usize>(width: usize) -> usize {
    // Prefer short equations for packing and delay. Exceeding the
    // physical input count incurs the cost of a second reduction.
    10 * width
        + 12 * width.saturating_sub(3)
        + 24 * width.saturating_sub(4)
        + 1000 * width.saturating_sub(WIDTH)
}

fn optimize<const WIDTH: usize>(
    columns: &[Vec<Wire>],
    rows: &[(usize, usize)],
    work: &mut usize,
) -> Option<(Vec<usize>, Vec<u16>)> {
    let n = columns.len();
    let states = 1 << n;
    let mut dict: Vec<usize> = (0..n).map(|i| 1 << i).collect();
    dict.resize(n + EXTRA_TERMS, 0);
    let choices: Vec<usize> = (1..states)
        .filter(|m| {
            columns
                .iter()
                .enumerate()
                .filter(|(i, _)| m & (1 << i) != 0)
                .map(|(_, pins)| pins.len())
                .sum::<usize>()
                <= WIDTH
        })
        .collect();
    let mut best = rows
        .iter()
        .map(|(mask, tail)| cost::<WIDTH>(mask.count_ones() as usize + tail))
        .sum::<usize>();
    // Try replacing one term at a time. Without that term, an equation
    // can either use the remaining LUTs alone, or add the new term once
    // and solve for the XOR difference. Always break ties by index.
    for _ in 0..=n {
        *work =
            work.checked_sub(dict.len() * (dict.len() * states + choices.len() * rows.len()))?;
        let mut update = None;
        for i in 0..dict.len() {
            let current = std::mem::take(&mut dict[i]);
            let without = subsets(&dict, states);
            dict[i] = current;
            for &candidate in &choices {
                let mut total = 0;
                for &(mask, tail) in rows {
                    let len = without[mask]
                        .count_ones()
                        .min(1 + without[mask ^ candidate].count_ones());
                    total += cost::<WIDTH>(len as usize + tail);
                    if total >= best {
                        break;
                    }
                }
                if total < best {
                    best = total;
                    update = Some((i, candidate));
                }
            }
        }
        let Some((index, term)) = update else {
            break;
        };
        dict[index] = term;
    }
    let lookup = subsets(&dict, states);
    let mut masks = Vec::with_capacity(rows.len());
    let mut used = 0;
    for &(target, tail) in rows {
        let mask = lookup[target];
        // A four-input mapper can combine up to seven signals using
        // one extra LUT. The parent balances that tree and checks the
        // final LUT count and every observable expression. The six-input
        // mapper still needs each row to fit one LUT for dual packing.
        let limit = if WIDTH == 4 { 7 } else { WIDTH };
        if mask == u16::MAX || mask.count_ones() as usize + tail > limit {
            return None;
        }
        masks.push(mask);
        used |= mask;
    }
    for (i, term) in dict.iter_mut().enumerate() {
        if used & (1 << i) == 0 {
            *term = 0;
        }
    }
    Some((dict, masks))
}

pub(super) fn factor<const WIDTH: usize>(
    rows: &mut [Row],
    emit: &mut impl FnMut(&Vec<Wire>) -> Option<Wire>,
) -> Option<()> {
    // Very wide reductions and two-input XORs frequently cross otherwise
    // independent buses. Keep them on the ordinary reduction path below.
    let mut occurrences = BTreeMap::<Wire, Vec<usize>>::new();
    for (i, row) in rows.iter().enumerate() {
        if (3..=4 * WIDTH).contains(&row.width()) {
            for &pin in &row.base.pins {
                occurrences.entry(pin).or_default().push(i);
            }
        }
    }
    let mut same = BTreeMap::<Vec<usize>, Vec<Wire>>::new();
    for (wire, indices) in occurrences {
        if indices.len() >= 3 {
            same.entry(indices).or_default().push(wire);
        }
    }
    let mut columns: Vec<_> = same
        .into_iter()
        .filter(|(_, pins)| (2..=WIDTH).contains(&pins.len()))
        .collect();
    columns.sort_unstable_by_key(|(_, pins)| pins[0]);
    let mut by_row = vec![Vec::new(); rows.len()];
    for (i, (indices, _)) in columns.iter().enumerate() {
        for &r in indices {
            by_row[r].push(i);
        }
    }
    let mut work = MAX_WORK;
    let mut changed = false;
    let mut seen = vec![false; columns.len()];
    for first in 0..columns.len() {
        if seen[first] {
            continue;
        }
        let mut pending = vec![first];
        seen[first] = true;
        let mut group = Vec::new();
        let mut indices = BTreeSet::new();
        while let Some(i) = pending.pop() {
            group.push(i);
            for &r in &columns[i].0 {
                if indices.insert(r) {
                    for &other in &by_row[r] {
                        if !seen[other] {
                            pending.push(other);
                            seen[other] = true;
                        }
                    }
                }
            }
        }
        if !(3..=MAX_COLUMNS).contains(&group.len()) || indices.len() < 2 * group.len() {
            continue;
        }
        group.sort_unstable();
        let inputs: Vec<_> = group.iter().map(|&i| columns[i].1.clone()).collect();
        let equations: Vec<_> = indices
            .iter()
            .map(|&r| {
                let mut mask = 0;
                let mut tail = rows[r].width();
                for (bit, &i) in group.iter().enumerate() {
                    if by_row[r].contains(&i) {
                        mask |= 1 << bit;
                        tail -= inputs[bit].len();
                    }
                }
                (mask, tail)
            })
            .collect();
        let (dict, masks) = optimize::<WIDTH>(&inputs, &equations, &mut work)?;
        let mut signals = vec![0; dict.len()];
        for (i, &value) in dict.iter().enumerate() {
            if value == 0 {
                continue;
            }
            let mut pins = Vec::new();
            for (bit, wires) in inputs.iter().enumerate() {
                if value & (1 << bit) != 0 {
                    pins.extend(wires);
                }
            }
            pins.sort_unstable();
            signals[i] = emit(&pins)?;
        }
        for (r, mask) in indices.into_iter().zip(masks) {
            let row = &mut rows[r];
            for pins in &inputs {
                for pin in pins {
                    row.base.pins.remove(pin);
                }
            }
            for (bit, &signal) in signals.iter().enumerate() {
                if mask & (1 << bit) != 0 {
                    row.terms.push(signal);
                }
            }
        }
        changed = true;
    }
    changed.then_some(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn four_input_reduction_can_split_an_overfull_row() {
        let cols = [vec![1, 2], vec![3, 4], vec![5, 6]];
        let mut budget = MAX_WORK;
        // One shared pair plus six unrelated inputs just fits two LUTs.
        let (_, masks) = optimize::<4>(&cols, &[(1, 6)], &mut budget).unwrap();
        assert_eq!(masks[0].count_ones(), 1);
        assert!(optimize::<4>(&cols, &[(1, 7)], &mut budget).is_none());
        assert!(optimize::<6>(&cols, &[(1, 6)], &mut budget).is_none());
    }

    #[test]
    fn every_subset_matches_brute_force_even_with_redundant_terms() {
        let dict = [3, 5, 6, 9, 10, 1, 0];
        let masks = subsets(&dict, 16);
        let eval = |select: u16| {
            dict.iter()
                .enumerate()
                .filter(|(i, _)| select & (1 << i) != 0)
                .fold(0, |x, (_, y)| x ^ y)
        };
        for (value, &mask) in masks.iter().enumerate() {
            let best = (0u16..1 << dict.len())
                .filter(|&m| eval(m) == value)
                .map(|m| m.count_ones())
                .min()
                .unwrap();
            assert_eq!(eval(mask), value);
            assert_eq!(mask.count_ones(), best);
        }
        assert_eq!(subsets(&[3, 5], 8)[1], u16::MAX);
    }

    #[test]
    fn dense_rows_use_legal_terms_and_preserve_inverted_outputs() {
        let mut rows = Vec::new();
        for mask in 1..16 {
            let mut pins = BTreeSet::from([9]);
            for i in 0..4 {
                if mask & (1 << i) != 0 {
                    pins.extend([1 + 2 * i, 2 + 2 * i]);
                }
            }
            rows.push(Row {
                output: 100 + mask,
                base: Expression {
                    pins,
                    phase: mask & 1 != 0,
                },
                terms: Vec::new(),
            });
        }
        let original: Vec<_> = rows.iter().map(|r| r.base.clone()).collect();
        let mut dictionary = BTreeMap::new();
        factor::<6>(&mut rows, &mut |pins| {
            assert!((2..=6).contains(&pins.len()));
            let signal = 20 + dictionary.len() as Wire;
            dictionary.insert(signal, pins.clone());
            Some(signal)
        })
        .unwrap();
        assert!(!dictionary.is_empty());
        for (row, before) in rows.iter().zip(original) {
            assert!((1..=6).contains(&row.width()));
            for bits in 0u64..512 {
                let parity =
                    |pins: &[Wire]| pins.iter().fold(0, |bit, w| bit ^ ((bits >> (w - 1)) & 1));
                let eval = |expr: &Expression| {
                    parity(&expr.pins.iter().copied().collect::<Vec<_>>()) ^ u64::from(expr.phase)
                };
                let result = row
                    .terms
                    .iter()
                    .fold(eval(&row.base), |bit, w| bit ^ parity(&dictionary[w]));
                assert_eq!(result, eval(&before));
            }
        }
        let mut exhausted = 0;
        assert!(optimize::<6>(
            &[vec![1, 2], vec![3, 4], vec![5, 6]],
            &[(7, 1)],
            &mut exhausted
        )
        .is_none());
    }
}
