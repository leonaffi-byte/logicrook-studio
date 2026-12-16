// SPDX-License-Identifier: MPL-2.0
//! Narrow GateMate EVB flow using an external OSS CAD Suite installation.
pub(super) mod netlist;
use super::{find_exe, NativeToolchain, ParsedConstraints};
use crate::core::UtilItem;
use std::{collections::BTreeSet, path::PathBuf};

pub struct Tools {
    pub pnr: PathBuf,
    root: PathBuf,
    pub pack: PathBuf,
}

impl Tools {
    pub fn configure(&self, cmd: &mut std::process::Command) {
        let current = std::env::var_os("PATH").unwrap_or_default();
        if let Ok(paths) = std::env::join_paths(
            [self.root.join("bin"), self.root.join("lib")]
                .into_iter()
                .chain(std::env::split_paths(&current)),
        ) {
            cmd.env("PATH", paths);
        }
        cmd.env("YOSYSHQ_ROOT", &self.root);
    }

    pub fn find(tc: &NativeToolchain) -> Result<Self, String> {
        let root = std::env::var_os("FPGAFLOW_GATEMATE")
            .or_else(|| std::env::var_os("FPGAFLOW_GOWIN"))
            .map(PathBuf::from)
            .unwrap_or_else(|| tc.root.clone());
        let bin = root.join("bin");
        let missing = || {
            "Set FPGAFLOW_GATEMATE to the OSS CAD Suite directory containing nextpnr-himbaechel, the CCGM1A1 chip database and gmpack.".to_owned()
        };
        if !root
            .join("share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin")
            .is_file()
        {
            return Err(missing());
        }
        Ok(Self {
            root,
            pnr: find_exe(&bin, &["nextpnr-himbaechel"]).ok_or_else(missing)?,
            pack: find_exe(&bin, &["gmpack"]).ok_or_else(missing)?,
        })
    }
}

// Expose only sites with known EVB functions. A site's capability is a
// property of the board wiring, not just a syntactically valid IO name.
fn role(site: &str) -> Option<&'static str> {
    match site {
        "IO_SB_A8" => Some("clock"),
        "IO_EB_B0" => Some("button"),
        "IO_EB_B1" | "IO_EB_B2" | "IO_EB_B3" | "IO_EB_B4" | "IO_EB_B5" | "IO_EB_B6"
        | "IO_EB_B7" | "IO_EB_B8" => Some("led"),
        _ => None,
    }
}

pub fn parse(text: &str) -> ParsedConstraints {
    let mut result = ParsedConstraints::default();
    let mut sites = BTreeSet::new();
    for (i, line) in text.lines().enumerate() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') || line.starts_with("//") {
            continue;
        }
        let fields: Vec<_> = line.split('"').collect();
        if let [prefix, name, loc, site, end] = fields.as_slice() {
            if prefix.trim() == "Net"
                && !name.is_empty()
                && name
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"_[]".contains(&c))
                && loc.split_whitespace().collect::<String>() == "Loc="
                && role(site).is_some()
                && (end.trim() == ";"
                    || (*site == "IO_SB_A8" && end.trim() == "| SCHMITT_TRIGGER=true;"))
                && sites.insert(*site)
                && !result.pins.contains_key(*name)
            {
                result.pins.insert(name.to_string(), site.to_string());
                continue;
            }
        }
        result.notes.push(format!(
            "Unsupported or duplicate GateMate EVB assignment at line {}.",
            i + 1
        ));
    }
    result
}

pub fn write(c: &ParsedConstraints) -> String {
    let mut out = String::new();
    for (name, site) in &c.pins {
        let option = if site == "IO_SB_A8" {
            " | SCHMITT_TRIGGER=true"
        } else {
            ""
        };
        out += &format!("Net \"{name}\" Loc = \"{site}\"{option};\n");
    }
    out
}

pub fn usage(report: &[u8]) -> Result<Vec<UtilItem>, String> {
    let json: serde_json::Value = serde_json::from_slice(report).map_err(|e| e.to_string())?;
    let mut items = vec![];
    for (name, entry) in json["utilization"]
        .as_object()
        .ok_or("Missing GateMate utilization")?
    {
        let used = entry["used"].as_u64().ok_or("Missing cell count")?;
        let total = entry["available"].as_u64().ok_or("Missing cell capacity")?;
        // Some packed internal cells have no standalone BEL capacity.
        if used > 0 && total > 0 {
            items.push(UtilItem {
                name: name.clone(),
                used,
                total,
                pct: (100 * used / total) as u32,
            });
        }
    }
    Ok(items)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ccf_checks_sites_and_duplicates() {
        let line = "Net \"clk\" Loc = \"IO_SB_A8\" | SCHMITT_TRIGGER=true;\n";
        let pins = parse(line);
        assert!(pins.notes.is_empty());
        assert_eq!(write(&pins), line);
        for bad in [
            line.repeat(2),
            line.replace("IO_SB_A8", "IO_SB_A9"),
            line.replace("true", "false"),
            format!("{line}Net \"other\" Loc = \"IO_SB_A8\";"),
        ] {
            assert!(!parse(&bad).notes.is_empty());
        }
    }
}

pub(super) fn validate(c: &ParsedConstraints, ports: &super::CheckPorts) -> Result<(), String> {
    if !ports.inouts.is_empty() {
        return Err("GateMate EVB preview does not support bidirectional ports.".into());
    }
    let mut count = 0;
    for (is_input, signals) in [(true, &ports.inputs), (false, &ports.outputs)] {
        for (name, width) in signals {
            for bit in 0..*width {
                let port = if *width == 1 {
                    name.clone()
                } else {
                    format!("{name}[{bit}]")
                };
                let site = c
                    .pins
                    .get(&port)
                    .ok_or_else(|| format!("Missing GateMate EVB assignment for {port}."))?;
                if !matches!(
                    (is_input, role(site)),
                    (true, Some("clock" | "button")) | (false, Some("led"))
                ) {
                    return Err(format!(
                        "EVB site {site} cannot be used in that direction for {port}."
                    ));
                }
                count += 1;
            }
        }
    }
    if count != c.pins.len() || !c.pins.values().any(|s| s == "IO_SB_A8") {
        return Err("Use the EVB oscillator and assign each port exactly once in the CCF.".into());
    }
    Ok(())
}
