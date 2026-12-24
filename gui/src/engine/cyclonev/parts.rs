// SPDX-License-Identifier: MPL-2.0
//! Cyclone V parts and pins generated from Mistral by scripts/mistral_catalog.py.
use std::{collections::BTreeMap, sync::OnceLock};

pub struct Part {
    pub name: &'static str,
    pub die: &'static str,
    pub package: &'static str,
    /// Limits of the ordered part. Several parts share a larger die, and the
    /// router only knows the die.
    pub alms: usize,
    pub m10k: usize,
}

type Pins = BTreeMap<(&'static str, &'static str, &'static str), &'static str>;

fn rows(text: &'static str) -> impl Iterator<Item = Vec<&'static str>> {
    text.lines()
        .filter(|l| !l.is_empty() && !l.starts_with('#'))
        .skip(1)
        .map(|l| l.split('\t').collect())
}

pub fn all() -> &'static [Part] {
    static PARTS: OnceLock<Vec<Part>> = OnceLock::new();
    PARTS.get_or_init(|| {
        rows(include_str!("../../../../lib/cyclonev_parts.tsv"))
            .map(|r| Part {
                name: r[0],
                die: r[2],
                package: r[3],
                alms: r[5].parse().expect("ALM count"),
                m10k: r[6].parse().expect("M10K count"),
            })
            .collect()
    })
}

pub fn find(name: &str) -> Result<&'static Part, String> {
    all()
        .iter()
        .find(|p| p.name == name)
        .ok_or_else(|| format!("{name} is not in the Cyclone V part table."))
}

impl Part {
    pub fn pins(&self, kind: &str) -> impl Iterator<Item = &'static str> {
        static PINS: OnceLock<Pins> = OnceLock::new();
        let pins = PINS.get_or_init(|| {
            rows(include_str!("../../../../lib/cyclonev_io.tsv"))
                .map(|r| ((r[0], r[1], r[2]), r[3]))
                .collect()
        });
        pins.get(&(self.die, self.package, kind))
            .copied()
            .into_iter()
            .flat_map(|list| list.split(','))
    }

    /// Refuse every ball that is not an ordinary fabric I/O, and say why.
    /// The router stops on these too, but later and without the reason.
    pub fn check_pin(&self, site: &str) -> Result<(), String> {
        let has = |kind| self.pins(kind).any(|s| s == site);
        if has("io") {
            return Ok(());
        }
        let reason = [
            ("config", "is a configuration pin"),
            ("jtag", "is a JTAG pin"),
            ("hps", "belongs to the hard processor"),
            ("hssi", "is a transceiver pin"),
        ]
        .into_iter()
        .find(|(kind, _)| has(kind))
        .map_or("is not a user I/O", |(_, why)| why);
        Err(format!(
            "PIN_{site} {reason} on {}. Use a fabric I/O pin.",
            self.name
        ))
    }
}
