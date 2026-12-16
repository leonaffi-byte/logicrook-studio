// SPDX-License-Identifier: MPL-2.0
//! The three original 7-series templates now live in the shared IP catalog.
use fpgaflow_studio::ip::CATALOG;

#[test]
fn original_series7_modules_keep_their_names_and_ports() {
    for (name, ports) in [
        ("clock_enable", &["clk", "rst", "tick", "DIVIDE"][..]),
        ("sync_level", &["clk", "level_in", "level_out"][..]),
        ("signed_product", &["clk", "a", "b", "product"][..]),
    ] {
        let entry = CATALOG.iter().find(|entry| entry.id == name).unwrap();
        for port in ports {
            assert!(entry
                .code
                .split(|c: char| !c.is_alphanumeric() && c != '_')
                .any(|token| token == *port));
        }
    }
}
