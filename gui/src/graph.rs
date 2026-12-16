// SPDX-License-Identifier: MPL-2.0
//! A versioned, feed-forward design using default catalog interfaces.
//! The graph format intentionally excludes raw HDL and expressions.
use crate::ip::CATALOG;
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

#[derive(Deserialize)]
pub struct Port {
    pub name: String,
    pub width: u32,
    pub signed: bool,
}

impl Port {
    pub fn kind(&self) -> String {
        format!("{}{}", if self.signed { "i" } else { "u" }, self.width)
    }

    fn decl(&self) -> String {
        let width = if self.width == 1 {
            String::new()
        } else {
            format!("[{}:0] ", self.width - 1)
        };
        format!("{}{}", if self.signed { "signed " } else { "" }, width)
    }
}

#[derive(Deserialize)]
pub struct Definition {
    pub clock: Option<String>,
    pub reset: Option<String>,
    pub inputs: Vec<Port>,
    pub outputs: Vec<Port>,
}

pub static PORTS: LazyLock<BTreeMap<String, Definition>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../lib/ip/ports.json")).expect("catalog ports")
});

#[derive(Deserialize, Serialize, Clone)]
#[serde(deny_unknown_fields)]
pub struct Block {
    pub id: u32,
    pub core: String,
    pub domain: String,
    pub divide: Option<u32>,
}

impl Block {
    pub fn new(id: u32, core: &str) -> Self {
        Self {
            id,
            core: core.into(),
            domain: "clk".into(),
            divide: (core == "clock_enable").then_some(25_000_000),
        }
    }
    pub fn pin(&self, name: &str) -> String {
        format!("b{}.{}", self.id, name)
    }
}

#[derive(Deserialize, Serialize, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Link {
    pub from: String,
    pub to: String,
    pub lsb: Option<u32>,
}

#[derive(Deserialize, Serialize, Clone)]
#[serde(deny_unknown_fields)]
pub struct Graph {
    pub version: u32,
    pub blocks: Vec<Block>,
    pub links: Vec<Link>,
}

impl Default for Graph {
    fn default() -> Self {
        let link = |from: &str, to: &str, lsb| Link {
            from: from.into(),
            to: to.into(),
            lsb,
        };
        Self {
            version: 1,
            blocks: vec![
                Block::new(1, "clock_enable"),
                Block::new(2, "gray_counter"),
                Block::new(3, "seven_segment"),
            ],
            links: vec![
                link("b1.tick", "b2.enable", None),
                link("b2.gray", "b3.digit", Some(0)),
                link("0", "b3.blank", None),
            ],
        }
    }
}

impl Graph {
    pub fn parse(text: &str) -> Result<Self, String> {
        let graph: Self = serde_json::from_str(text).map_err(|err| err.to_string())?;
        graph.validate()?;
        Ok(graph)
    }

    pub fn json(&self) -> Result<String, String> {
        self.validate()?;
        serde_json::to_string_pretty(self)
            .map(|s| s + "\n")
            .map_err(|err| err.to_string())
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.version != 1 {
            return Err(format!("Unsupported graph version {}.", self.version));
        }
        if self.blocks.is_empty() || self.blocks.len() > 128 {
            return Err("Use between 1 and 128 blocks.".into());
        }
        let mut inputs = BTreeMap::new();
        let mut outputs = BTreeMap::new();
        let mut dependencies = BTreeMap::<u32, BTreeSet<u32>>::new();
        for b in &self.blocks {
            let def = PORTS
                .get(&b.core)
                .ok_or_else(|| format!("Unknown catalog block {}.", b.core))?;
            if b.domain != "clk" {
                return Err(format!("Block {} uses an unsupported clock domain.", b.id));
            }
            if dependencies.insert(b.id, BTreeSet::new()).is_some() {
                return Err(format!("Duplicate block {}.", b.id));
            }
            if b.divide.is_some() != (b.core == "clock_enable")
                || b.divide.is_some_and(|n| !(1..=1_000_000_000).contains(&n))
            {
                return Err("Only clock_enable accepts a divide value (1 to 1000000000).".into());
            }
            for p in &def.inputs {
                inputs.insert(b.pin(&p.name), (p, b.id));
            }
            for p in &def.outputs {
                outputs.insert(b.pin(&p.name), (p, b.id));
            }
        }
        let mut driven = BTreeSet::new();
        for link in &self.links {
            let &(dst, to) = inputs
                .get(&link.to)
                .ok_or_else(|| format!("Unknown input {}.", link.to))?;
            if !driven.insert(&link.to) {
                return Err(format!("Multiple drivers on {}.", link.to));
            }
            if dst.name == "arst_in" {
                return Err("An asynchronous reset must remain an external input.".into());
            }
            if matches!(link.from.as_str(), "0" | "1") {
                if link.lsb.is_some() || dst.width != 1 || dst.signed {
                    return Err("Tie only unsigned single bits high or low.".into());
                }
                continue;
            }
            let &(src, from) = outputs
                .get(&link.from)
                .ok_or_else(|| format!("Unknown output {}.", link.from))?;
            let compatible = match link.lsb {
                None => src.width == dst.width && src.signed == dst.signed,
                Some(at) => {
                    !src.signed
                        && !dst.signed
                        && src.width > dst.width
                        && at <= src.width - dst.width
                }
            };
            if !compatible {
                return Err(format!(
                    "Incompatible connection from {} ({}) to {} ({}).",
                    link.from,
                    src.kind(),
                    link.to,
                    dst.kind()
                ));
            }
            dependencies.get_mut(&to).unwrap().insert(from);
        }
        while !dependencies.is_empty() {
            let Some((&ready, _)) = dependencies.iter().find(|(_, set)| set.is_empty()) else {
                return Err("Feedback is unsupported. Remove the cycle.".into());
            };
            dependencies.remove(&ready);
            for deps in dependencies.values_mut() {
                deps.remove(&ready);
            }
        }
        Ok(())
    }

    pub fn hdl(&self) -> Result<String, String> {
        self.validate()?;
        let mut decls = vec!["input wire clk".to_owned(), "input wire rst".to_owned()];
        let mut instances = String::new();
        let mut used = BTreeSet::new();
        for block in &self.blocks {
            let def = &PORTS[&block.core];
            let mut pins = Vec::new();
            if def.clock.is_some() {
                pins.push(".clk(clk)".into());
            }
            if def.reset.as_deref() == Some("sync_high") {
                pins.push(".rst(rst)".into());
            }
            for (direction, ports) in [("input", &def.inputs), ("output", &def.outputs)] {
                for p in ports {
                    let key = block.pin(&p.name);
                    let value = if let Some(link) = self.links.iter().find(|l| l.to == key) {
                        if matches!(link.from.as_str(), "0" | "1") {
                            format!("1'b{}", link.from)
                        } else {
                            let mut net = link.from.replace('.', "_");
                            if let Some(low) = link.lsb {
                                net += &format!("[{}:{low}]", low + p.width - 1);
                            }
                            net
                        }
                    } else {
                        let name = key.replace('.', "_");
                        decls.push(format!("{direction} wire {}{name}", p.decl()));
                        name
                    };
                    pins.push(format!(".{}({value})", p.name));
                }
            }
            let param = block
                .divide
                .map(|v| format!(" #(.DIVIDE({v}))"))
                .unwrap_or_default();
            instances += &format!(
                "    {}{param} b{}({});\n",
                block.core,
                block.id,
                pins.join(", ")
            );
            used.insert(block.core.as_str());
        }
        let mut result=format!("// Generated by LogicRook block editor, format 1.\nmodule graph_top(\n    {}\n);\n{}endmodule\n",decls.join(",\n    "),instances);
        for id in used {
            let entry = CATALOG
                .iter()
                .find(|e| e.id == id)
                .ok_or_else(|| format!("Missing catalog entry {id}."))?;
            result += "\n";
            result += &entry.code;
            result += "\n";
        }
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn graph_round_trip_and_catalog() {
        let g = Graph::default();
        let hdl = g.hdl().unwrap();
        assert!(hdl.contains(".digit(b2_gray[3:0])"));
        assert_eq!(
            Graph::parse(&g.json().unwrap()).unwrap().hdl().unwrap(),
            hdl
        );
        assert_eq!(PORTS.len(), CATALOG.len());
        for entry in CATALOG.iter() {
            let graph = Graph {
                version: 1,
                blocks: vec![Block::new(1, entry.id)],
                links: vec![],
            };
            assert!(graph.hdl().unwrap().contains(&entry.code));
        }
    }
    #[test]
    fn invalid_graphs_are_rejected() {
        let g = Graph::default();
        for change in [
            |g: &mut Graph| g.links.push(g.links[0].clone()),
            |g: &mut Graph| g.links[1].lsb = None,
            |g: &mut Graph| g.links[1].lsb = Some(5),
            |g: &mut Graph| g.blocks[1].domain = "usb".into(),
            |g: &mut Graph| g.blocks[0].divide = Some(0),
            |g: &mut Graph| g.version = 2,
            |g: &mut Graph| g.blocks[1].id = 1,
            |g: &mut Graph| g.links[0].from = "b1.clk".into(),
            |g: &mut Graph| g.links[0].from = "b2.gray".into(),
        ] {
            let mut bad = g.clone();
            change(&mut bad);
            assert!(bad.hdl().is_err());
        }
        let mut cycle = g;
        cycle.links[0].from = "b2.gray".into();
        cycle.links[0].lsb = Some(0);
        assert!(cycle.hdl().unwrap_err().contains("Feedback"));
        let mut mismatch = Graph {
            version: 1,
            blocks: vec![
                Block::new(1, "fir_smoother"),
                Block::new(2, "gray_to_binary"),
            ],
            links: vec![Link {
                from: "b1.filtered".into(),
                to: "b2.gray".into(),
                lsb: None,
            }],
        };
        assert!(mismatch.hdl().unwrap_err().contains("i16"));
        mismatch.blocks[1] = Block::new(2, "reset_sync");
        mismatch.links[0].to = "b2.arst_in".into();
        assert!(mismatch.hdl().unwrap_err().contains("asynchronous"));
    }
}
