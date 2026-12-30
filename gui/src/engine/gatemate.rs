// SPDX-License-Identifier: MPL-2.0
//! GateMate EVB A1 and dual-die A2 using the open OSS CAD Suite.
pub(super) mod netlist;
use super::{NativeToolchain, ParsedConstraints};
use crate::core::UtilItem;
use std::{collections::BTreeSet, path::PathBuf};

pub struct Tools {
    pub pnr: PathBuf,
    root: PathBuf,
    pub pack: PathBuf,
}

pub fn root(tc: &NativeToolchain, device: &str) -> Option<PathBuf> {
    let db = format!("share/nextpnr/himbaechel/gatemate/chipdb-{device}.bin");
    root_with(
        std::env::var_os("FPGAFLOW_GATEMATE"),
        crate::packs::resolve_pack_dir(crate::packs::ToolPack::GateMate),
        std::env::var_os("FPGAFLOW_GOWIN"),
        &tc.root,
        super::gowin::root(tc),
        &db,
        &crate::packs::system_path_dirs(),
    )
}

pub(crate) fn root_with(
    env_gatemate: Option<std::ffi::OsString>,
    pack_dir: Option<PathBuf>,
    env_gowin: Option<std::ffi::OsString>,
    tc_root: &std::path::Path,
    gowin_fallback: Option<PathBuf>,
    db_rel: &str,
    path_dirs: &[PathBuf],
) -> Option<PathBuf> {
    if let Some(v) = env_gatemate.filter(|s| !s.is_empty()) {
        return crate::packs::trusted_env_dir_path(&PathBuf::from(v));
    }
    if let Some(pack) = pack_dir.and_then(|p| crate::packs::trusted_env_dir_path(&p)) {
        return Some(pack);
    }
    if let Some(v) = env_gowin.filter(|s| !s.is_empty()) {
        return crate::packs::trusted_env_dir_path(&PathBuf::from(v));
    }
    if crate::packs::trusted_env_dir_path(tc_root).is_some() && tc_root.join(db_rel).is_file() {
        return Some(tc_root.to_path_buf());
    }
    if let Some(gw) = gowin_fallback.and_then(|p| crate::packs::trusted_env_dir_path(&p)) {
        if gw.join(db_rel).is_file() {
            return Some(gw);
        }
    }
    crate::packs::find_prefix_in_path_dirs("nextpnr-himbaechel", path_dirs, |p| {
        crate::packs::validate_pack_dir(crate::packs::ToolPack::GateMate, p).is_ok()
    })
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

    pub fn find(tc: &NativeToolchain, device: &str) -> Result<Self, String> {
        let db = format!("share/nextpnr/himbaechel/gatemate/chipdb-{device}.bin");
        let missing = || {
            format!("Install or link the gatemate pack (`fpgaflow pack link gatemate <dir>`) or set FPGAFLOW_GATEMATE to the OSS CAD Suite directory containing nextpnr-himbaechel, the {device} chip database and gmpack.")
        };
        let root = root(tc, device).ok_or_else(missing)?;
        if !root.join(db).is_file() {
            return Err(missing());
        }
        Ok(Self {
            pnr: crate::packs::find_bin_exe_in_dir(&root, "nextpnr-himbaechel").ok_or_else(missing)?,
            pack: crate::packs::find_bin_exe_in_dir(&root, "gmpack").ok_or_else(missing)?,
            root,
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

// Single-die A2 banks in Peppercorn's FBGA324 mapping. Exclude bank WA
// (configuration) and mirrored sites except the dedicated clock below.
fn a2_gpio(site: &str) -> bool {
    let Some(rest) = site.strip_prefix("IO_") else {
        return false;
    };
    let Some((bank, pad)) = rest.split_once('_') else {
        return false;
    };
    matches!(bank, "EA" | "EB" | "NB" | "SA" | "WC")
        && matches!(pad.as_bytes(), [b'A' | b'B', b'0'..=b'8'])
}

// Peppercorn chip.py get_package_pads, CCGM1A1 FBGA324. DS1001
// lists all 162 GPIOs, including the dual-purpose WA bank.
fn a1_gpio(site: &str) -> bool {
    a2_gpio(site)
        || site
            .strip_prefix("IO_")
            .and_then(|s| s.split_once('_'))
            .is_some_and(|(bank, pad)| {
                matches!(bank, "NA" | "SB" | "WA" | "WB")
                    && matches!(pad.as_bytes(), [b'A' | b'B', b'0'..=b'8'])
            })
}

/// Package I/O sites for GateMate CCGM1A1 and CCGM1A2 (FBGA324), matching the CCF validator.
pub(crate) fn user_pins(device: &str, package: &str) -> Result<Vec<(String, String)>, String> {
    let dev = device.trim().to_ascii_uppercase();
    if !matches!(dev.as_str(), "CCGM1A1" | "CCGM1A2") {
        return Err(format!("Unknown GateMate device {device}."));
    }
    if !package.trim().eq_ignore_ascii_case("FBGA324") {
        return Err(format!("{dev} requires package FBGA324."));
    }
    let banks: &[&str] = if dev == "CCGM1A2" {
        &["EA", "EB", "NB", "SA", "WC"]
    } else {
        &["EA", "EB", "NA", "NB", "SA", "SB", "WA", "WB", "WC"]
    };
    let mut pins = Vec::new();
    for &bank in banks {
        for half in ['A', 'B'] {
            for idx in 0..=8u8 {
                let site = format!("IO_{bank}_{half}{idx}");
                let func = if dev == "CCGM1A2" {
                    "GPIO"
                } else {
                    match role(&site) {
                        Some("clock") => "EVB clock input",
                        Some("button") => "EVB button",
                        Some("led") => "EVB LED",
                        _ if matches!(site.as_str(), "IO_SB_A5" | "IO_SB_A6" | "IO_SB_A7") => {
                            "clock input (BOARD=custom)"
                        }
                        _ if bank == "WA" => "GPIO (config bank WA, BOARD=custom)",
                        _ => "GPIO (BOARD=custom)",
                    }
                };
                pins.push((site, func.to_string()));
            }
        }
    }
    if dev == "CCGM1A2" {
        pins.push(("IO_SB_A8".to_string(), "clock input".to_string()));
    }
    Ok(pins)
}

fn settings(end: &str) -> Option<std::collections::BTreeMap<String, String>> {
    let mut values = std::collections::BTreeMap::new();
    let mut fields = end.trim().strip_suffix(';')?.split('|');
    if !fields.next()?.trim().is_empty() {
        return None;
    }
    for field in fields {
        let (key, value) = field.split_once('=')?;
        let key = key.trim().to_ascii_uppercase();
        let value = value.trim().to_ascii_lowercase();
        match (key.as_str(), value.as_str()) {
            ("DRIVE", "3" | "6" | "9" | "12")
            | ("SLEW", "fast" | "slow")
            | ("PULLUP" | "PULLDOWN" | "SCHMITT_TRIGGER", "true" | "false") => (),
            _ => return None,
        }
        if values.insert(key, value).is_some() {
            return None;
        }
    }
    if ["PULLUP", "PULLDOWN"]
        .iter()
        .all(|k| values.get(*k).is_some_and(|v| v == "true"))
    {
        return None;
    }
    Some(values)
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
            let options = settings(end);
            if prefix.trim() == "Net"
                && !name.is_empty()
                && name
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"_[]".contains(&c))
                && loc.split_whitespace().collect::<String>() == "Loc="
                && a1_gpio(site)
                && options.is_some()
                && sites.insert(*site)
                && !result.pins.contains_key(*name)
            {
                if let Some(v) = options.filter(|v| !v.is_empty()) {
                    result.ccf_io.insert(name.to_string(), v);
                }
                result.pins.insert(name.to_string(), site.to_string());
                continue;
            }
        }
        result.notes.push(format!(
            "Unsupported or duplicate GateMate assignment at line {}.",
            i + 1
        ));
    }
    result
}

pub fn write(c: &ParsedConstraints) -> String {
    let mut out = String::new();
    for (name, site) in &c.pins {
        let option: String = match c.ccf_io.get(name) {
            Some(set) => set.iter().map(|(k, v)| format!(" | {k}={v}")).collect(),
            // Newly placed board clocks keep the EVB default.
            None if site == "IO_SB_A8" => " | SCHMITT_TRIGGER=true".into(),
            None => String::new(),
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

// Project Peppercorn libgm/src/Bitstream.cpp. Both CRCs start at the
// opcode, so the payload CRC covers the header CRC too.
fn crc(data: &[u8]) -> [u8; 2] {
    let mut value = 0xffffu16;
    for &byte in data {
        value ^= byte as u16;
        for _ in 0..8 {
            value = (value >> 1) ^ if value & 1 == 1 { 0x8408 } else { 0 };
        }
    }
    (!value).to_le_bytes()
}

pub(super) fn check_a2(path: &std::path::Path) -> Result<usize, String> {
    let image = std::fs::read(path).map_err(|e| e.to_string())?;
    validate_a2(&image)
        .ok_or_else(|| "CCGM1A2 bitstream failed dual-die framing or CRC checks.".to_string())
}

fn validate_a2(mut bytes: &[u8]) -> Option<usize> {
    let mut count = 0;
    let mut config = 0;
    let mut paths = Vec::new();
    let mut d2d = Vec::new();
    let mut writes = 0;
    while !bytes.is_empty() {
        let op = bytes[0];
        let (header, len) = match op {
            0xd2 => (
                3,
                u16::from_be_bytes(bytes.get(1..3)?.try_into().ok()?) as usize,
            ),
            _ => (2, *bytes.get(1)? as usize),
        };
        let end = header + 2 + len;
        let cmd = bytes.get(..end + 2)?;
        if crc(&cmd[..header]) != cmd[header..header + 2] || crc(&cmd[..end]) != cmd[end..] {
            return None;
        }
        let data = &cmd[header + 2..end];
        bytes = &bytes[cmd.len()..];
        count += 1;
        match op {
            0xd9 if len == 1 => paths.push(data[0]),
            0xd8 if len == 1 => d2d.push(data[0]),
            0xca if len > 0 => writes += 1,
            0xdb if len == 12 && writes > 0 => {
                match config {
                    0 if paths == [1, 2, 16] && d2d == [4] && data[0] == 0x10 => (),
                    1 if paths == [1, 16] && d2d == [1] && data[0] == 0x13 => (),
                    _ => return None,
                }
                config += 1;
                paths.clear();
                d2d.clear();
                writes = 0;
            }
            0xc1 | 0xc8 | 0xd2 | 0xdd => (),
            _ => return None,
        }
        if matches!(op, 0xd9 | 0xdb) {
            bytes = bytes.strip_prefix(&[0, 0, 0, 0, 0x33, 0, 0, 0, 0])?;
        } else if op == 0xc1 {
            bytes = bytes.strip_prefix(&[0; 12])?;
        }
        if config == 2 {
            return bytes.is_empty().then_some(count);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn a2_pins_and_commands() {
        assert_eq!(crc(b"123456789"), [0x6e, 0x90]);
        assert!(a2_gpio("IO_WC_A8"));
        assert!(a2_gpio("IO_EA_B0"));
        for site in ["IO_WA_A0", "IO_WB_A2", "IO_SB_A1", "IO_NA_A0", "IO_SA_A9"] {
            assert!(!a2_gpio(site));
        }
        let mut image = Vec::new();
        for (path, d2d, status) in [(vec![1, 2, 16], 4, 0x10), (vec![1, 16], 1, 0x13)] {
            let mut cmd = |op, data: &[u8]| {
                let start = image.len();
                image.extend([op, data.len() as u8]);
                image.extend(crc(&image[start..]));
                image.extend(data);
                image.extend(crc(&image[start..]));
                if matches!(op, 0xd9 | 0xdb) {
                    image.extend([0, 0, 0, 0, 0x33, 0, 0, 0, 0]);
                }
            };
            for p in path {
                cmd(0xd9, &[p]);
            }
            cmd(0xd8, &[d2d]);
            cmd(0xca, &[1]);
            cmd(0xdb, &[status; 12]);
        }
        assert_eq!(validate_a2(&image), Some(11));
        for n in 0..image.len() {
            assert!(validate_a2(&image[..n]).is_none());
            image[n] ^= 1;
            assert!(validate_a2(&image).is_none());
            image[n] ^= 1;
        }
    }
    #[test]
    fn custom_ccf_keeps_electrical_properties_and_rejects_conflicts() {
        let text="Net \"clk\" Loc = \"IO_SB_A5\" | PULLDOWN=true | SCHMITT_TRIGGER=false;\nNet \"q\" Loc = \"IO_WA_B8\" | DRIVE=12 | SLEW=fast;\n";
        let pins = parse(text);
        assert_eq!(write(&pins), text);
        let ports = super::super::CheckPorts {
            inputs: vec![("clk".into(), 1)],
            outputs: vec![("q".into(), 1)],
            inouts: vec![],
            ..Default::default()
        };
        assert!(validate("CCGM1A1", &pins, &ports, true, "clk").is_ok());
        assert!(validate("CCGM1A1", &pins, &ports, false, "clk").is_err());
        assert!(validate("CCGM1A2", &pins, &ports, true, "clk").is_err());
        for bad in [
            "DRIVE=7",
            "SLEW=high",
            "DRIVE=9 | DRIVE=3",
            "PULLUP=true | PULLDOWN=true",
            "DRIVE=9; junk",
        ] {
            assert!(!parse(&text.replace("DRIVE=12", bad)).notes.is_empty());
        }
        for bad in [
            text.replace("SB_A5", "SB_A4"),
            text.replace("PULLDOWN=true", "DRIVE=3"),
            text.replace("DRIVE=12", "SCHMITT_TRIGGER=false"),
        ] {
            assert!(validate("CCGM1A1", &parse(&bad), &ports, true, "clk").is_err());
        }
    }

    #[test]
    fn ccf_checks_sites_and_duplicates() {
        let line = "Net \"clk\" Loc = \"IO_SB_A8\" | SCHMITT_TRIGGER=true;\n";
        let pins = parse(line);
        assert!(pins.notes.is_empty());
        assert_eq!(write(&pins), line);
        for bad in [
            line.repeat(2),
            line.replace("IO_SB_A8", "IO_SB_A9"),
            line.replace("true", "maybe"),
            format!("{line}Net \"other\" Loc = \"IO_SB_A8\";"),
        ] {
            assert!(!parse(&bad).notes.is_empty());
        }
    }

    #[test]
    fn root_discovery_precedence_env_over_pack_over_path() {
        let base = super::super::new_run_dir("gm_prec").unwrap();
        let write_exe = |p: PathBuf| {
            std::fs::write(&p, b"").unwrap();
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o755)).unwrap();
            }
        };
        let make = |name: &str| {
            let d = base.join(name);
            std::fs::create_dir_all(d.join("bin")).unwrap();
            std::fs::create_dir_all(d.join("share/nextpnr/himbaechel/gatemate")).unwrap();
            write_exe(d.join(format!("bin/nextpnr-himbaechel{}", std::env::consts::EXE_SUFFIX)));
            write_exe(d.join(format!("bin/gmpack{}", std::env::consts::EXE_SUFFIX)));
            std::fs::write(d.join("share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin"), b"").unwrap();
            d
        };
        let env_d = make("env");
        let pack_d = make("pack");
        let path_d = make("path");
        let tc = base.join("tc");
        let gowin_d = base.join("gowin_none");
        let db = "share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin";
        let path_dirs = vec![path_d.join("bin")];

        assert_eq!(root_with(None, None, None, &tc, Some(gowin_d.clone()), db, &path_dirs), Some(path_d));
        assert_eq!(root_with(None, Some(pack_d.clone()), None, &tc, Some(gowin_d.clone()), db, &path_dirs), Some(pack_d.clone()));
        assert_eq!(
            root_with(Some(env_d.as_os_str().to_os_string()), Some(pack_d.clone()), None, &tc, Some(gowin_d.clone()), db, &path_dirs),
            Some(env_d)
        );
        // Relative or '..' env overrides return None (never PathBuf::new()).
        assert_eq!(
            root_with(Some(std::ffi::OsString::from(".")), Some(pack_d.clone()), None, &tc, Some(gowin_d.clone()), db, &path_dirs),
            None
        );
        assert_eq!(
            root_with(None, None, Some(std::ffi::OsString::from("relative_gowin")), &tc, Some(gowin_d), db, &path_dirs),
            None
        );
        let _ = std::fs::remove_dir_all(&base);
    }
}

pub(super) fn validate(
    device: &str,
    c: &ParsedConstraints,
    ports: &super::CheckPorts,
    custom: bool,
    clock: &str,
) -> Result<(), String> {
    if !ports.inouts.is_empty() && (!custom || device != "CCGM1A1") {
        return Err("Bidirectional ports require a custom A1 board.".into());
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
                    .ok_or_else(|| format!("Missing GateMate assignment for {port}."))?;
                if let Some(options) = c.ccf_io.get(&port) {
                    for (key, value) in options {
                        if (!ports.inouts.contains(name)
                            && is_input == matches!(key.as_str(), "SLEW" | "DRIVE"))
                            || (device == "CCGM1A1"
                                && !custom
                                && !(site == "IO_SB_A8"
                                    && key == "SCHMITT_TRIGGER"
                                    && value == "true"))
                        {
                            return Err(format!("Unsupported {key} for {port} on {site}."));
                        }
                    }
                }
                let allowed = if device == "CCGM1A2" {
                    a2_gpio(site) || (is_input && site == "IO_SB_A8")
                } else if custom {
                    a1_gpio(site)
                        && (port != clock
                            || (is_input
                                && matches!(
                                    site.as_str(),
                                    "IO_SB_A5" | "IO_SB_A6" | "IO_SB_A7" | "IO_SB_A8"
                                )))
                } else {
                    matches!(
                        (is_input, role(site)),
                        (true, Some("clock" | "button")) | (false, Some("led"))
                    )
                };
                if !allowed {
                    return Err(format!(
                        "{device} site {site} cannot be used in that direction for {port}."
                    ));
                }
                count += 1;
            }
        }
    }
    if count != c.pins.len()
        || ((!custom || device == "CCGM1A2") && !c.pins.values().any(|s| s == "IO_SB_A8"))
    {
        return Err(
            "Use IO_SB_A8 for the clock and assign each port exactly once in the CCF.".into(),
        );
    }
    Ok(())
}
