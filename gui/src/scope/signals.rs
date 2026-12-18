// SPDX-License-Identifier: MPL-2.0
//! The signals of an elaborated design, under their HDL names and bit numbers.

use serde::Serialize;
use serde_json::{Map, Value};
use std::collections::{BTreeMap, HashMap};

const RESERVED_MODULES: [&str; 2] = ["ff_scope_user", "ff_live_scope"];
const RESERVED_SIGNALS: [&str; 6] = ["ff_scope_tx", "ff_scope_rx", "ff_scope_clk", "ff_scope_probe", "ff_scope_hold", "ff_scope_busy"];

#[derive(Serialize, Clone, Debug)]
pub struct Signal {
    pub name: String,
    pub msb: i64,
    pub lsb: i64,
    pub width: u32,
    pub src: String,
    /// The clock of the flip-flop that drives the signal, if one does.
    pub clock: Option<String>,
    /// Net numbers, lowest bit first. Constant bits have none.
    #[serde(skip)]
    pub(crate) nets: Vec<Option<u64>>,
}

impl Signal {
    /// Yosys slices count from the lowest stored bit and ignore the declared range.
    pub fn raw_slice(&self, msb: i64, lsb: i64) -> Result<(u32, u32), String> {
        let (low, high) = (self.msb.min(self.lsb), self.msb.max(self.lsb));
        if !(low..=high).contains(&msb) || !(low..=high).contains(&lsb) {
            return Err(match self.width {
                1 => format!("{} has one bit, number {}.", self.name, self.lsb),
                _ => format!("{} has bits {} to {}. [{msb}:{lsb}] is outside.", self.name, self.msb, self.lsb),
            });
        }
        let raw = |index: i64| (index - self.lsb).unsigned_abs() as u32;
        if raw(msb) < raw(lsb) {
            return Err(format!("{0} is numbered the other way round. Use {0}[{lsb}:{msb}].", self.name));
        }
        Ok((raw(msb), raw(lsb)))
    }
}

#[derive(Serialize, Clone, Debug, PartialEq, Eq)]
pub struct UserPort {
    pub name: String,
    pub direction: String,
    pub msb: i64,
    pub lsb: i64,
}

#[derive(Serialize, Clone, Debug)]
pub struct Design {
    pub top: String,
    pub signals: Vec<Signal>,
    pub ports: Vec<UserPort>,
    /// The top module has the serial link of a system, `ff_link`.
    #[serde(skip)]
    pub(crate) has_link: bool,
    /// The clock net of each flip-flop output net.
    #[serde(skip)]
    pub(crate) clock_of: HashMap<u64, u64>,
    #[serde(skip)]
    pub(crate) net_names: HashMap<u64, String>,
}

impl Design {
    pub fn find(&self, name: &str) -> Result<&Signal, String> {
        if let Some(signal) = self.signals.iter().find(|s| s.name == name) {
            return Ok(signal);
        }
        let mut near: Vec<_> = self.signals.iter()
            .map(|s| (distance(name, &s.name), s.name.as_str()))
            .filter(|(d, _)| *d <= 1 + name.chars().count() / 4)
            .collect();
        near.sort();
        near.truncate(3);
        let near: Vec<_> = near.into_iter().map(|(_, n)| n).collect();
        let hint = if near.is_empty() { String::new() } else { format!(" Did you mean {}?", near.join(", ")) };
        Err(format!("The design has no signal {name}.{hint}"))
    }
}

/// Number of single-letter edits between two names, ignoring case.
fn distance(a: &str, b: &str) -> usize {
    let b: Vec<char> = b.to_lowercase().chars().collect();
    let mut row: Vec<usize> = (0..=b.len()).collect();
    for (i, x) in a.to_lowercase().chars().enumerate() {
        let mut diagonal = std::mem::replace(&mut row[0], i + 1);
        for (j, y) in b.iter().enumerate() {
            let change = diagonal + usize::from(x != *y);
            diagonal = row[j + 1];
            row[j + 1] = change.min(diagonal + 1).min(row[j] + 1);
        }
    }
    row[b.len()]
}

pub(crate) fn range(v: &Value, width: usize) -> (i64, i64) {
    let offset = v["offset"].as_i64().unwrap_or(0);
    let far = offset + width.max(1) as i64 - 1;
    if v["upto"].as_i64() == Some(1) { (offset, far) } else { (far, offset) }
}

fn nets(v: &Value) -> Vec<Option<u64>> {
    v.as_array().map(|bits| bits.iter().map(Value::as_u64).collect()).unwrap_or_default()
}

/// Only plain names are offered. They are later written into a Yosys script.
fn listed(name: &str, vhdl: bool) -> bool {
    let plain = !name.is_empty() && name.chars().all(|c| c.is_ascii_alphanumeric() || "_.[]".contains(c));
    plain && !(vhdl && ghdl_name(name.rsplit('.').next().unwrap_or(name)))
}

/// GHDL calls the nets it invents n1, n2, n3_o, n4_q.
fn ghdl_name(name: &str) -> bool {
    let number = name.split('_').next().unwrap_or(name);
    number.strip_prefix('n').is_some_and(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
}

pub fn parse_design(json: &Value, vhdl: bool) -> Result<Design, String> {
    let empty = Map::new();
    let modules = json["modules"].as_object().unwrap_or(&empty);
    let top = crate::analysis::find_top_module(modules).ok_or("The design has no top module.")?;
    let module = &modules[&top];
    let section = |name: &str| module[name].as_object().unwrap_or(&empty);

    let reserved = |name: &str| Err(format!("The design already uses the name {name}, which the analyzer needs. Rename it."));
    let scopes = section("cells").values().filter_map(|c| c["attributes"]["module"].as_str());
    for name in modules.keys().map(String::as_str).chain(scopes) {
        // A module with parameters is called $paramod\name\WIDTH=8.
        if let Some(name) = RESERVED_MODULES.iter().find(|r| name.split('\\').any(|part| part == **r)) {
            return reserved(name);
        }
    }
    let has_link = section("cells").get("ff_link").and_then(|c| c["attributes"]["module"].as_str())
        .is_some_and(|module| module.split('\\').any(|part| part == "ff_system_link"));
    for name in section("ports").keys().chain(section("netnames").keys()) {
        if RESERVED_SIGNALS.contains(&name.as_str()) {
            return reserved(name);
        }
    }

    let mut clock_of = HashMap::new();
    for cell in section("cells").values() {
        let kind = cell["type"].as_str().unwrap_or("").to_ascii_lowercase();
        if !(kind.contains("dff") || kind == "trellis_ff") {
            continue;
        }
        let pins = &cell["connections"];
        let clock = [&pins["CLK"], &pins["C"]].into_iter().find_map(|c| nets(c).first().copied().flatten());
        if let Some(clock) = clock {
            clock_of.extend(nets(&pins["Q"]).into_iter().flatten().map(|q| (q, clock)));
        }
    }

    // A net usually has one name per level of hierarchy. Show the outermost.
    let mut names: BTreeMap<u64, (bool, usize, usize, String)> = BTreeMap::new();
    for (name, net) in section("netnames") {
        let (msb, lsb) = range(net, nets(&net["bits"]).len());
        for (i, id) in nets(&net["bits"]).into_iter().enumerate() {
            let Some(id) = id else { continue };
            let index = if msb >= lsb { lsb + i as i64 } else { lsb - i as i64 };
            let text = if msb == lsb { name.clone() } else { format!("{name}[{index}]") };
            let rank = (!listed(name, vhdl), name.matches('.').count(), text.len(), text);
            match names.get(&id) {
                Some(best) if *best <= rank => {}
                _ => { names.insert(id, rank); }
            }
        }
    }
    let net_names: HashMap<u64, String> = names.into_iter().map(|(id, rank)| (id, rank.3)).collect();

    let mut signals: Vec<Signal> = section("netnames").iter()
        .filter(|(name, net)| net["hide_name"].as_u64() != Some(1) && listed(name, vhdl))
        .map(|(name, net)| {
            let nets = nets(&net["bits"]);
            let (msb, lsb) = range(net, nets.len());
            let clock = nets.iter().flatten().find_map(|n| clock_of.get(n)).and_then(|c| net_names.get(c)).cloned();
            Signal {
                name: name.clone(),
                msb,
                lsb,
                width: nets.len() as u32,
                src: net["attributes"]["src"].as_str().unwrap_or("").into(),
                clock,
                nets,
            }
        })
        .filter(|s| s.width > 0)
        .collect();
    signals.sort_by(|a, b| a.name.cmp(&b.name));
    let ports = section("ports").iter()
        .map(|(name, port)| {
            let (msb, lsb) = range(port, nets(&port["bits"]).len());
            UserPort { name: name.clone(), direction: port["direction"].as_str().unwrap_or("").into(), msb, lsb }
        })
        .collect();
    Ok(Design { top, signals, ports, has_link, clock_of, net_names })
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use serde_json::json;

    /// `clk` drives a packed-up state register, `clk2` drives `other`.
    pub(crate) fn sample() -> serde_json::Value {
        json!({"modules": {"demo": {
            "attributes": {"top": "00000000000000000000000000000001"},
            "ports": {
                "clk": {"direction": "input", "bits": [2]},
                "clk2": {"direction": "input", "bits": [3]},
                "uart_tx": {"direction": "output", "bits": [4]},
                "uart_rx": {"direction": "input", "bits": [5]},
                "led": {"direction": "output", "bits": [10, 11, 12, 13]},
                "sda": {"direction": "inout", "bits": [6]}
            },
            "cells": {
                "$procdff$1": {"type": "$dff", "attributes": {},
                    "connections": {"CLK": [2], "D": ["x"], "Q": [10, 11, 12, 13, 14, 15, 16, 17]}},
                "$procdff$2": {"type": "$sdffe", "attributes": {},
                    "connections": {"CLK": [3], "D": ["x"], "Q": [20]}},
                "ff": {"type": "SB_DFF", "attributes": {}, "connections": {"C": [2], "D": ["0"], "Q": [21]}},
                "core": {"type": "$scopeinfo", "attributes": {"module": "cpu"}, "connections": {}}
            },
            "netnames": {
                "clk": {"hide_name": 0, "bits": [2], "attributes": {"src": "demo.v:3.1-3.4"}},
                "core.clk": {"hide_name": 0, "bits": [2], "attributes": {}},
                "clk2": {"hide_name": 0, "bits": [3], "attributes": {}},
                "uart_tx": {"hide_name": 0, "bits": [4], "attributes": {}},
                "uart_rx": {"hide_name": 0, "bits": [5], "attributes": {}},
                "sda": {"hide_name": 0, "bits": [6], "attributes": {}},
                "led": {"hide_name": 0, "bits": [10, 11, 12, 13], "attributes": {}},
                "hi": {"hide_name": 0, "offset": 4, "bits": [10, 11, 12, 13, 14, 15, 16, 17], "attributes": {"src": "demo.v:7.1-7.4"}},
                "up": {"hide_name": 0, "upto": 1, "bits": [30, 31, 32, 33, 34, 35, 36, 37], "attributes": {}},
                "core.mem_valid": {"hide_name": 0, "bits": [21], "attributes": {}},
                "core.mem_ready": {"hide_name": 0, "bits": ["1"], "attributes": {}},
                "other": {"hide_name": 0, "bits": [20], "attributes": {}},
                "n9_q": {"hide_name": 0, "bits": [21], "attributes": {}},
                "core.n12": {"hide_name": 0, "bits": [21], "attributes": {}},
                "nine": {"hide_name": 0, "bits": [21], "attributes": {}},
                "$0\\hi[7:0]": {"hide_name": 1, "bits": [40], "attributes": {}},
                "odd;name": {"hide_name": 0, "bits": [41], "attributes": {}}
            }
        }}})
    }

    fn names(d: &Design) -> Vec<&str> {
        d.signals.iter().map(|s| s.name.as_str()).collect()
    }

    #[test]
    fn signals_ports_and_clocks() {
        let d = parse_design(&sample(), false).unwrap();
        assert_eq!(d.top, "demo");
        let get = |n: &str| d.signals.iter().find(|s| s.name == n).unwrap_or_else(|| panic!("{n}"));
        let hi = get("hi");
        assert_eq!((hi.msb, hi.lsb, hi.width, hi.src.as_str()), (11, 4, 8, "demo.v:7.1-7.4"));
        assert_eq!((get("up").msb, get("up").lsb), (0, 7));
        // The output port is a plain copy of the register and gets its clock.
        assert_eq!(get("led").clock.as_deref(), Some("clk"));
        assert_eq!(get("other").clock.as_deref(), Some("clk2"));
        assert_eq!(get("core.mem_valid").clock.as_deref(), Some("clk"));
        assert_eq!(get("core.mem_ready").clock, None);
        assert!(names(&d).contains(&"n9_q"));
        assert!(!names(&d).iter().any(|n| n.contains(['$', ';'])));
        let led = d.ports.iter().find(|p| p.name == "led").unwrap();
        assert_eq!((led.direction.as_str(), led.msb, led.lsb), ("output", 3, 0));
    }

    #[test]
    fn generated_vhdl_names_are_hidden() {
        let d = parse_design(&sample(), true).unwrap();
        assert!(!names(&d).contains(&"n9_q") && !names(&d).contains(&"core.n12"));
        assert!(names(&d).contains(&"nine"));
    }

    #[test]
    fn bit_numbering() {
        let d = parse_design(&sample(), false).unwrap();
        assert_eq!(d.find("hi").unwrap().raw_slice(7, 4).unwrap(), (3, 0));
        assert_eq!(d.find("hi").unwrap().raw_slice(11, 11).unwrap(), (7, 7));
        assert_eq!(d.find("up").unwrap().raw_slice(0, 3).unwrap(), (7, 4));
        let err = d.find("up").unwrap().raw_slice(3, 0).unwrap_err();
        assert!(err.contains("up[0:3]"), "{err}");
        let err = d.find("hi").unwrap().raw_slice(3, 0).unwrap_err();
        assert!(err.contains("11 to 4"), "{err}");
    }

    #[test]
    fn missing_probe() {
        let d = parse_design(&sample(), false).unwrap();
        let err = d.find("core.mem_vald").unwrap_err();
        assert!(err.contains("core.mem_vald") && err.contains("core.mem_valid"), "{err}");
        let err = d.find("completely_unrelated_thing").unwrap_err();
        assert!(!err.contains("Did you mean"), "{err}");
    }

    #[test]
    fn reserved_names() {
        for (path, name) in [("ports", "ff_scope_tx"), ("ports", "ff_scope_rx"), ("netnames", "ff_scope_probe")] {
            let mut v = sample();
            v["modules"]["demo"][path][name] = json!({"direction": "output", "bits": [50], "attributes": {}});
            let err = parse_design(&v, false).unwrap_err();
            assert!(err.contains(name), "{err}");
        }
        let mut v = sample();
        v["modules"]["demo"]["cells"]["core"]["attributes"]["module"] = json!("$paramod\\ff_live_scope\\WIDTH=8");
        assert!(parse_design(&v, false).unwrap_err().contains("ff_live_scope"));
        let top = sample()["modules"]["demo"].clone();
        let err = parse_design(&json!({"modules": {"ff_scope_user": top}}), false).unwrap_err();
        assert!(err.contains("ff_scope_user"), "{err}");
        assert!(parse_design(&json!({"modules": {}}), false).is_err());
    }
}
