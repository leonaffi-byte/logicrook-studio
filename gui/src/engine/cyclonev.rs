// SPDX-License-Identifier: MPL-2.0
//! Mistral preview. Explicit fabric I/O assignments for every catalogued part.
pub(super) mod netlist;
pub(super) mod ram_proof;
pub(super) mod pad;
mod parts;
#[cfg(test)]
mod faults;
use super::{CheckPorts, ParsedConstraints, PartChoice};
use crate::core::DeviceRow;
use crate::workspace::{BoardPreset, BOARD_PRESETS};
use std::{collections::BTreeSet, path::PathBuf};

pub fn router(toolchain: &std::path::Path) -> Result<PathBuf, String> {
    router_with(
        toolchain,
        std::env::var_os("FPGAFLOW_MISTRAL"),
        crate::packs::resolve_pack_dir(crate::packs::ToolPack::CycloneV),
        &crate::packs::system_path_dirs(),
    )
}

pub(crate) fn router_with(
    toolchain: &std::path::Path,
    env_val: Option<std::ffi::OsString>,
    pack_dir: Option<PathBuf>,
    path_dirs: &[PathBuf],
) -> Result<PathBuf, String> {
    let missing = || {
        "Install or link the cyclonev pack (`fpgaflow pack link cyclonev <dir>`), install nextpnr-mistral in toolchain/mistral, or set FPGAFLOW_MISTRAL.".into()
    };
    if let Some(val) = env_val.filter(|v| !v.is_empty()) {
        let root = crate::packs::trusted_env_dir_path(&PathBuf::from(val)).ok_or_else(missing)?;
        return crate::packs::find_tool_in_dir(&root, "nextpnr-mistral").ok_or_else(missing);
    }
    if let Some(pack) = pack_dir.and_then(|p| crate::packs::trusted_env_dir_path(&p)) {
        if let Some(exe) = crate::packs::find_tool_in_dir(&pack, "nextpnr-mistral") {
            return Ok(exe);
        }
    }
    let bundled = toolchain.join("mistral");
    if let Some(valid) = crate::packs::trusted_env_dir_path(&bundled) {
        if let Some(exe) = crate::packs::find_tool_in_dir(&valid, "nextpnr-mistral") {
            return Ok(exe);
        }
    }
    crate::packs::find_in_path_dirs("nextpnr-mistral", path_dirs).ok_or_else(missing)
}

/// The exact order code selects the die, package and image ID.
pub(super) fn resolve(dev: &DeviceRow, rest: &str, speed: &str) -> Result<PartChoice, String> {
    if !rest.is_empty() || !speed.trim().is_empty() {
        return Err("Cyclone V requires the exact part, including its speed grade.".into());
    }
    let part = parts::find(&dev.device)?;
    Ok(PartChoice {
        part: part.name.into(),
        package: part.package.into(),
        speed: String::new(),
        message: None,
    })
}

/// Location assignments only, in either argument order, with an optional
/// quoted port and trailing comment. The router ignores or misreads the rest.
fn assignment(line: &str) -> Option<(&str, &str)> {
    let mut words: Vec<_> = line.split_ascii_whitespace().collect();
    if let Some(i) = words.iter().position(|w| w.starts_with('#')) {
        words.truncate(i);
    }
    let (pin, name) = match words.as_slice() {
        ["set_location_assignment", pin, "-to", name] | ["set_location_assignment", "-to", name, pin] => (*pin, *name),
        _ => return None,
    };
    let name = name.strip_prefix('"').map_or(Some(name), |n| n.strip_suffix('"'))?;
    let site = pin.strip_prefix("PIN_")?;
    let letters = site.bytes().take_while(u8::is_ascii_uppercase).count();
    let ball = letters > 0 && letters < site.len() && site.bytes().skip(letters).all(|b| b.is_ascii_digit());
    let port = !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"_[]".contains(&b));
    (ball && port).then_some((site, name))
}

pub fn parse(text: &str) -> ParsedConstraints {
    let mut c = ParsedConstraints::default();
    let mut placed = BTreeSet::new();
    for (i, line) in text.lines().enumerate() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        match assignment(line) {
            Some((site, name)) if !c.pins.contains_key(name) && placed.insert(site) => {
                c.pins.insert(name.into(), site.into());
            }
            _ => c.notes.push(format!("QSF line {} has an unsupported or duplicate pin assignment.", i + 1)),
        }
    }
    c
}

pub fn write(c: &ParsedConstraints) -> String {
    c.pins
        .iter()
        .map(|(port, site)| format!("set_location_assignment PIN_{site} -to {port}\n"))
        .collect()
}

fn profile(device: &str) -> Option<&'static BoardPreset> {
    BOARD_PRESETS.iter().find(|b| b.flow == "cyclonev" && b.device == device)
}

/// Offer the same subset in the CLI and pin planner as the QSF validator.
pub(crate) fn user_pins(device: &str, package: &str) -> Result<Vec<(&'static str, &'static str)>, String> {
    let part = parts::find(&device.to_ascii_uppercase())?;
    if !package.eq_ignore_ascii_case(part.package) {
        return Err(format!("{} requires package {}.", part.name, part.package));
    }
    let board = profile(part.name);
    Ok(part.pins("io").filter_map(|pin| {
        let role = match board {
            None => "fabric I/O",
            Some(b) if b.clk_pin == pin => "clock input",
            Some(b) if b.leds.split(',').any(|led| pin == led) => "LED output",
            _ => return None,
        };
        Some((pin, role))
    }).collect())
}

#[cfg(test)]
fn validate(device: &str, c: &ParsedConstraints, ports: &CheckPorts) -> Result<(), String> {
    validate_project(device, c, ports, false)
}

pub(super) fn validate_project(device: &str, c: &ParsedConstraints, ports: &CheckPorts, custom: bool) -> Result<(), String> {
    let part = parts::find(device)?;
    let board = if custom { None } else { profile(device) };
    if board.is_some() && !ports.inouts.is_empty() {
        return Err("Bidirectional ports require a custom Cyclone V board.".into());
    }
    let mut placed = BTreeSet::new();
    for (input, signals) in [(true, &ports.inputs), (false, &ports.outputs)] {
        for (name, width) in signals {
            for bit in 0..*width {
                let key = if *width == 1 { name.clone() } else { format!("{name}[{bit}]") };
                let site = c.pins.get(&key).ok_or_else(|| format!("Missing QSF assignment for {key}."))?;
                part.check_pin(site).map_err(|e| format!("{key}: {e}"))?;
                if !placed.insert(site) {
                    return Err(format!("PIN_{site} is assigned more than once."));
                }
                if let Some(b) = board {
                    if (input && site != b.clk_pin) || (!input && !b.leds.split(',').any(|s| s == site)) {
                        return Err(format!("The {} preview accepts only its clock input and LED outputs. Check {key} on PIN_{site}.", b.name));
                    }
                }
            }
        }
    }
    if let Some(b) = board {
        if placed.len() != c.pins.len() || !placed.iter().any(|s| *s == b.clk_pin) {
            return Err(format!("Assign the {} clock and every LED output exactly once.", b.name));
        }
    }
    if placed.is_empty() || placed.len() != c.pins.len() {
        return Err("Every QSF assignment must match one top-level port bit.".into());
    }
    Ok(())
}

/// Check the routed pads, then the limits of the ordered part. The router
/// allows the whole die, for example twice the logic of a 5CEBA2.
pub fn check_routed(device: &str, bytes: &[u8], c: &ParsedConstraints) -> Result<(), String> {
    let part = parts::find(device)?;
    let json: serde_json::Value = serde_json::from_slice(bytes).map_err(|e| e.to_string())?;
    verify_pads(&json,c)?;
    let cells = json["modules"].as_object().and_then(|m| m.values().next()).and_then(|t| t["cells"].as_object());
    let (mut alms, mut m10k) = (BTreeSet::new(), 0);
    for (name, cell) in cells.ok_or("Missing routed cells")? {
        let bel = cell["attributes"]["NEXTPNR_BEL"].as_str().unwrap_or_default();
        let mut fields = bel.split('.');
        match fields.next().unwrap_or_default() {
            "MISTRAL_COMB" | "MISTRAL_MCOMB" | "MISTRAL_FF" => {
                let at: Vec<u32> = fields.filter_map(|n| n.parse().ok()).collect();
                let [x, y, z] = at[..] else {
                    return Err(format!("Unexpected location of {name}: {bel}"));
                };
                // Two LUT and four register positions form one ALM.
                alms.insert((x, y, z / 6));
            }
            "MISTRAL_M10K" => m10k += 1,
            _ => {}
        }
    }
    for (what, used, limit) in [("ALMs", alms.len(), part.alms), ("M10K blocks", m10k, part.m10k)] {
        if used > limit {
            return Err(format!("The design uses {used} {what}, but {} has {limit}.", part.name));
        }
    }
    Ok(())
}

/// Verify that each top-level bit reaches an actual placed IO cell bearing
/// its requested location. A QSF directive alone is not proof of placement.
#[cfg(test)]
fn check_pads(bytes: &[u8], c: &ParsedConstraints) -> Result<(), String> {
    let json: serde_json::Value = serde_json::from_slice(bytes).map_err(|e| e.to_string())?;
    verify_pads(&json,c)
}

fn verify_pads(json: &serde_json::Value, c: &ParsedConstraints) -> Result<(), String> {
    let top = json["modules"]
        .as_object()
        .and_then(|m| m.values().next())
        .ok_or("Missing routed top")?;
    let cells = top["cells"].as_object().ok_or("Missing routed cells")?;
    // Index pads in one traversal, independent of the top-level bus width.
    let mut pads = std::collections::HashMap::new();
    let mut locations = BTreeSet::new();
    for cell in cells.values().filter(|cell| {
        matches!(
            cell["type"].as_str(),
            Some("MISTRAL_OB" | "MISTRAL_IB" | "MISTRAL_IO")
        )
    }) {
        let pad = cell["connections"]["PAD"]
            .as_array()
            .filter(|v| v.len() == 1)
            .and_then(|v| v[0].as_u64())
            .ok_or("Malformed Mistral pad")?;
        let bel = cell["attributes"]["NEXTPNR_BEL"]
            .as_str()
            .ok_or("Unplaced Mistral pad")?;
        if !bel.starts_with("MISTRAL_IO.")
            || !locations.insert(bel)
            || pads.insert(pad, cell).is_some()
        {
            return Err(format!(
                "Invalid or duplicate Mistral I/O placement at {bel}"
            ));
        }
    }
    let mut seen = BTreeSet::new();
    for (name, port) in top["ports"].as_object().ok_or("Missing routed ports")? {
        let bits = port["bits"].as_array().ok_or("Missing pin vector")?;
        for (index, bit) in bits.iter().enumerate() {
            let key = if bits.len() == 1 {
                name.clone()
            } else {
                format!("{name}[{index}]")
            };
            let pin = c
                .pins
                .get(&key)
                .ok_or_else(|| format!("Unexpected routed port {key}"))?;
            let expected = format!("PIN_{pin}");
            let cell = pads
                .remove(&bit.as_u64().ok_or("Invalid pad net")?)
                .ok_or("Missing Mistral pad")?;
            let valid = matches!(
                (port["direction"].as_str(), cell["type"].as_str()),
                (Some("input"), Some("MISTRAL_IB"))
                    | (Some("output"), Some("MISTRAL_OB" | "MISTRAL_IO"))
                    | (Some("inout"), Some("MISTRAL_IO"))
            );
            if !valid || cell["attributes"]["LOC"] != expected || !seen.insert(key.clone()) {
                return Err(format!("Could not verify {key} placement at {expected}."));
            }
        }
    }
    if !pads.is_empty() || seen.len() != c.pins.len() {
        return Err("Routed pin count differs from QSF.".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reject_pin_drift_and_extra_directives() {
        let text = "set_location_assignment PIN_V11 -to clk\n";
        let c = parse(text);
        assert_eq!(write(&c), text);
        assert!(!parse(&text.repeat(2)).notes.is_empty());
        assert!(!parse("set_global_assignment -name DEVICE unknown")
            .notes
            .is_empty());
        let data = serde_json::json!({"modules":{"top":{"ports":{"clk":{"direction":"input","bits":[1]}},"cells":{"pin":{
            "type":"MISTRAL_IB","connections":{"PAD":[1]},"attributes":{"LOC":"PIN_V11","NEXTPNR_BEL":"MISTRAL_IO.1"}}}}}});
        let data = data.to_string();
        check_pads(data.as_bytes(), &c).unwrap();
        assert!(check_pads(data.replace("V11", "U11").as_bytes(), &c).is_err());
    }

    fn ports(inputs: &[(&str, usize)], outputs: &[(&str, usize)]) -> CheckPorts {
        let list = |p: &[(&str, usize)]| p.iter().map(|(n, w)| (n.to_string(), *w as _)).collect();
        CheckPorts { inputs: list(inputs), outputs: list(outputs), inouts: Vec::new(), floating: Default::default() }
    }

    fn qsf(pins: &[(&str, &str)]) -> ParsedConstraints {
        let c = parse(&pins.iter().map(|(n, p)| format!("set_location_assignment PIN_{p} -to {n}\n")).collect::<String>());
        assert!(c.notes.is_empty(), "{:?}", c.notes);
        c
    }

    #[test]
    fn accept_equivalent_location_syntax_only() {
        let c = parse("set_location_assignment -to clk PIN_V11 # oscillator\r\nset_location_assignment PIN_AA24 -to \"led[1]\"\n");
        assert!(c.notes.is_empty());
        assert_eq!((c.pins["clk"].as_str(), c.pins["led[1]"].as_str()), ("V11", "AA24"));
        for bad in [
            "set_location_assignment PIN_V11 -to \"\"",
            "set_location_assignment PIN_V11 -to \"clk",
            "set_location_assignment PIN_V11 -to clk;",
            "set_location_assignment PIN_11 -to clk",
            "set_location_assignment PIN_V -to clk",
            "set_location_assignment PIN_v11 -to clk",
            "set_location_assignment IOBANK_3A -to clk",
            "set_location_assignment PIN_V11 -to clk -to led",
            "set_instance_assignment -name IO_STANDARD \"1.8 V\" -to clk",
            "source board.tcl",
        ] {
            assert_eq!(parse(bad).notes.len(), 1, "{bad}");
        }
    }

    #[test]
    fn protect_reserved_pins_and_boards() {
        let io = ports(&[("clk", 1)], &[("q", 1)]);
        let check = |part: &str, clk: &str, q: &str| validate(part, &qsf(&[("clk", clk), ("q", q)]), &io);
        check("5CEBA4F23C8", "M9", "AA2").unwrap();
        for (part, pin, why) in [
            ("5CEBA4F23C8", "A2", "configuration"),
            ("5CEBA4F23C8", "M5", "JTAG"),
            ("5CEBA4F23C8", "ZZ9", "not a user I/O"),
            ("5CSEBA6U23C8", "H28", "hard processor"),
            ("5CGXFC4C6F23C7", "Y4", "transceiver"),
        ] {
            let error = check(part, "V11", pin).or_else(|_| check(part, pin, "V11")).unwrap_err();
            assert!(error.contains(why), "{part} {pin}: {error}");
        }
        // The same package without a board accepts pins a board must not drive.
        check("5CSEBA6U23C8", "V11", "AH17").unwrap();
        assert!(check("5CSEBA6U23I7", "V11", "AH17").unwrap_err().contains("DE10-Nano"));
        check("5CSEBA6U23I7", "V11", "W15").unwrap();
        // Extra, missing and bidirectional assignments.
        let c = qsf(&[("clk", "M9"), ("q", "AA2"), ("z", "AA1")]);
        assert!(validate("5CEBA4F23C8", &c, &io).is_err());
        assert!(validate("5CEBA4F23C8", &qsf(&[("clk", "M9")]), &io).is_err());
        let both = CheckPorts { inouts: vec!["sda".into()], ..ports(&[], &[]) };
        assert!(validate("5CEBA4F23C8", &qsf(&[("sda", "AA2")]), &both).is_err());
    }

    #[test]
    fn catalogue_rows_match_the_part_table() {
        let rows = crate::core::parse_device_table(include_str!("../../../lib/cyclonev.tsv")).unwrap();
        assert_eq!(rows.len(), parts::all().len());
        for (row, part) in rows.iter().zip(parts::all()) {
            assert_eq!((row.device.as_str(), row.nextpnr.as_str(), row.die.as_str()), (part.name, part.name, part.die));
            assert_eq!(resolve(row, "", "").unwrap().package, part.package);
            assert_eq!(row.packages, [part.package]);
            assert!(part.name.contains(part.package) && part.check_pin("GND").is_err());
        }
        assert!(resolve(&rows[0], "X", "").is_err() && resolve(&rows[0], "", "6").is_err());
        for b in BOARD_PRESETS.iter().filter(|b| b.flow == "cyclonev") {
            let part = parts::find(b.device).unwrap();
            assert_eq!(part.package, b.package);
            for pin in b.leds.split(',').chain([b.clk_pin]) {
                part.check_pin(pin).unwrap();
            }
        }
    }

    #[test]
    fn enforce_the_ordered_part_not_the_die() {
        let build = |alms: usize| {
            let mut cells = serde_json::Map::new();
            for i in 0..alms {
                for z in [0, 5] {
                    let bel = format!("MISTRAL_FF.{}.{}.{}", i / 1000, i / 10 % 100, i % 10 * 6 + z);
                    cells.insert(format!("{i}_{z}"), serde_json::json!({"type":"MISTRAL_FF","attributes":{"NEXTPNR_BEL":bel}}));
                }
            }
            serde_json::json!({"modules":{"top":{"ports":{},"cells":cells}}}).to_string()
        };
        let c = ParsedConstraints::default();
        check_routed("5CEBA2F23C8", build(9430).as_bytes(), &c).unwrap();
        assert!(check_routed("5CEBA2F23C8", build(9431).as_bytes(), &c).unwrap_err().contains("9430"));
        check_routed("5CEBA4F23C8", build(9431).as_bytes(), &c).unwrap();
    }

    #[test]
    fn router_discovery_precedence_env_over_pack_over_bundled_over_path() {
        let base = super::super::new_run_dir("cv_prec").unwrap();
        let exe_name = format!("nextpnr-mistral{}", std::env::consts::EXE_SUFFIX);
        let write_exe = |p: &std::path::Path| {
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(p, b"").unwrap();
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                std::fs::set_permissions(p, std::fs::Permissions::from_mode(0o755)).unwrap();
            }
        };
        let make = |name: &str| {
            let d = base.join(name);
            let f = d.join("bin").join(&exe_name);
            write_exe(&f);
            (d, f)
        };
        let (env_d, env_exe) = make("env");
        let (pack_d, pack_exe) = make("pack");
        let (path_d, path_exe) = make("path");
        let tc = base.join("tc");
        std::fs::create_dir_all(&tc).unwrap();
        let path_dirs = vec![path_d.join("bin")];

        assert_eq!(router_with(&tc, None, None, &path_dirs).unwrap(), path_exe);
        let (_, bundled_exe) = make("tc/mistral");
        assert_eq!(router_with(&tc, None, None, &path_dirs).unwrap(), bundled_exe);
        assert_eq!(router_with(&tc, None, Some(pack_d.clone()), &path_dirs).unwrap(), pack_exe);
        assert_eq!(
            router_with(&tc, Some(env_d.as_os_str().to_os_string()), Some(pack_d.clone()), &path_dirs).unwrap(),
            env_exe
        );
        // Relative or '..' FPGAFLOW_MISTRAL must be refused (never fall back or execute relative path).
        assert!(router_with(&tc, Some(std::ffi::OsString::from(".")), Some(pack_d.clone()), &path_dirs).is_err());
        assert!(router_with(&tc, Some(env_d.join("..").join("env").into_os_string()), Some(pack_d), &path_dirs).is_err());

        // Symlinked higher-priority candidate must be rejected in favor of a valid non-symlink fallback.
        let sym_pack = base.join("sym_pack");
        std::fs::create_dir_all(&sym_pack).unwrap();
        #[cfg(windows)]
        {
            assert!(std::process::Command::new("cmd")
                .args(["/c", "mklink", "/J"])
                .arg(sym_pack.join("bin"))
                .arg(env_d.join("bin"))
                .stdout(std::process::Stdio::null())
                .stderr(std::process::Stdio::null())
                .status()
                .unwrap()
                .success());
        }
        #[cfg(unix)]
        {
            std::fs::create_dir_all(sym_pack.join("bin")).unwrap();
            std::os::unix::fs::symlink(&env_exe, sym_pack.join("bin").join(&exe_name)).unwrap();
        }
        // Higher-priority sym_pack has a symlinked bin/nextpnr-mistral; lower-priority bundled_exe must win!
        assert_eq!(router_with(&tc, None, Some(sym_pack.clone()), &path_dirs).unwrap(), bundled_exe);
        // Inside the same env dir, symlinked bin/nextpnr-mistral is skipped in favor of real root nextpnr-mistral!
        let root_fallback = sym_pack.join(&exe_name);
        write_exe(&root_fallback);
        assert_eq!(
            router_with(&tc, Some(sym_pack.as_os_str().to_os_string()), None, &path_dirs).unwrap(),
            root_fallback
        );
        let _ = crate::chipdb::delete(&sym_pack.join("bin"));
        let _ = std::fs::remove_dir_all(&base);
    }
}
