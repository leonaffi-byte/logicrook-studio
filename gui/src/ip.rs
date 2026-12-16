// SPDX-License-Identifier: MPL-2.0
//! Shared, offline IP catalog. Configurable entries use the same default
//! generator as the parameter editor. Fixed modules have one source on disk.
use crate::wizards::{generate_ip, IpConfig, IpKind};
use std::sync::LazyLock;

/// Original HDL from the IP catalog is offered separately under ISC.
pub const IP_LICENSE: &str = include_str!("../../lib/ip/LICENSE");

pub(crate) fn with_ip_notice(mut source: String, vhdl: bool) -> String {
    let prefix = if vhdl { "--" } else { "//" };
    source.push_str(&format!("\n{prefix} SPDX-License-Identifier: ISC\n"));
    for line in IP_LICENSE.lines() {
        source.push_str(prefix);
        if !line.is_empty() {
            source.push(' ');
            source.push_str(line);
        }
        source.push('\n');
    }
    source
}

pub struct Entry {
    pub id: &'static str,
    pub category: &'static str,
    pub title: &'static str,
    pub description: &'static str,
    pub generator: Option<IpKind>,
    pub code: String,
}

impl Entry {
    /// A throughput-preserving alternative plus the number of register
    /// stages in the default implementation. All alternatives add one stage.
    pub fn pipeline(&self) -> Option<(&'static str, usize)> {
        match self.id {
            "population_count" => {
                Some((include_str!("../../lib/ip/pipelined/population_count.v"), 0))
            }
            "fir_smoother" => Some((include_str!("../../lib/ip/pipelined/fir_smoother.v"), 1)),
            "signed_product" => Some((include_str!("../../lib/ip/pipelined/signed_product.v"), 2)),
            _ => None,
        }
    }

    pub fn matches(&self, query: &str) -> bool {
        if query.is_empty() {
            return true;
        }
        let fields = format!(
            "{} {} {} {}",
            self.id, self.title, self.category, self.description
        )
        .to_lowercase();
        query
            .to_lowercase()
            .split_whitespace()
            .all(|term| fields.contains(term))
    }
}

type Module = (
    &'static str,
    &'static str,
    &'static str,
    &'static str,
    &'static str,
);
const MODULES: &[Module] = include!("../../lib/ip/index.rs");

pub static CATALOG: LazyLock<Vec<Entry>> = LazyLock::new(|| {
    let mut entries = Vec::new();
    for kind in IpKind::ALL {
        let id = kind.default_name();
        let config = IpConfig {
            kind,
            name: id.into(),
            ..Default::default()
        };
        entries.push(Entry {
            id,
            category: "Configurable",
            title: kind.label(),
            description: kind.desc(),
            generator: Some(kind),
            code: generate_ip(&config).expect("valid catalog defaults").code,
        });
    }
    for &(id, category, title, description, source) in MODULES {
        entries.push(Entry {
            id,
            category,
            title,
            description,
            generator: None,
            code: source.into(),
        });
    }
    entries.sort_by_key(|e| (e.generator.is_none(), e.category, e.title));
    entries
});

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn complete_catalog_has_distinct_verilog_modules() {
        let mut ids = std::collections::HashSet::new();
        assert_eq!(CATALOG.len(), 100);
        for e in CATALOG.iter() {
            assert!(ids.insert(e.id));
            assert!(e
                .id
                .bytes()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_'));
            assert!(e.code.contains(&format!("module {}", e.id)), "{}", e.id);
            assert!(e.code.contains("endmodule"));
            assert!(e.matches(e.id));
            let notice = with_ip_notice(String::new(), false);
            assert!(e.code.ends_with(&notice), "Missing ISC notice for {}", e.id);
            if let Some((alt, _)) = e.pipeline() {
                assert!(alt.ends_with(&notice), "Missing pipeline notice for {}", e.id);
            }
        }
        assert!(CATALOG.iter().any(|e| e.matches("decoder quadrature")));
    }
}
