// SPDX-License-Identifier: MPL-2.0
//! Writes the generated files of a system into its project. A file that the user changed is kept.

use super::{config::*, generate::*};
use crate::engine::NativeToolchain;
use crate::scope::signals::UserPort;
use crate::workspace::{constraints_ext, BoardPreset};
use sha2::{Digest, Sha256};
use std::{collections::{BTreeMap, BTreeSet}, fmt::{self, Write}, fs, io, path::Path, sync::atomic::AtomicBool};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FileState {
    Missing,
    Current,
    /// As generated earlier, from another description or by another version.
    Outdated,
    /// Changed by hand, or not a generated file at all.
    Edited,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum GenerateError {
    /// These files were changed by hand. Nothing was written.
    Edited(Vec<String>),
    Other(String),
}

impl From<String> for GenerateError {
    fn from(text: String) -> Self {
        Self::Other(text)
    }
}

impl fmt::Display for GenerateError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Edited(files) => write!(f, "Nothing was generated. These generated files were changed by hand: {}.", files.join(", ")),
            Self::Other(text) => f.write_str(text),
        }
    }
}

fn file_state(path: &Path, wanted: &str) -> FileState {
    let text = match fs::read(path) {
        Ok(bytes) => String::from_utf8_lossy(&bytes).replace("\r\n", "\n"),
        Err(e) if e.kind() == io::ErrorKind::NotFound => return FileState::Missing,
        Err(_) => return FileState::Edited,
    };
    if text == wanted {
        FileState::Current
    } else if is_sealed(&text) {
        FileState::Outdated
    } else {
        FileState::Edited
    }
}

pub fn state(project: &Path, files: &[(String, String)]) -> Vec<(String, FileState)> {
    files.iter().map(|(name, text)| (name.clone(), file_state(&project.join(name), text))).collect()
}

/// Replaces a file in one step, so that a full disk or a crash never leaves half of it.
pub(super) fn replace(path: &Path, text: &str) -> Result<(), String> {
    let failed = |e: io::Error| format!("Cannot write {}: {e}", path.display());
    if let Some(folder) = path.parent() {
        fs::create_dir_all(folder).map_err(failed)?;
    }
    let mut temporary = path.as_os_str().to_owned();
    temporary.push(".new");
    fs::write(&temporary, text).and_then(|_| fs::rename(&temporary, path)).map_err(|e| {
        let _ = fs::remove_file(&temporary);
        failed(e)
    })
}

/// Writes the files that differ and returns their names. If one of them was changed by hand,
/// writes nothing unless `replace_edited` is set.
pub fn write(project: &Path, files: &[(String, String)], replace_edited: bool) -> Result<Vec<String>, GenerateError> {
    let states = state(project, files);
    let edited = states.iter().filter(|(_, s)| *s == FileState::Edited).map(|(name, _)| name.clone()).collect::<Vec<_>>();
    if !edited.is_empty() && !replace_edited {
        return Err(GenerateError::Edited(edited));
    }
    let mut written = Vec::new();
    for ((name, text), (_, state)) in files.iter().zip(states) {
        if state != FileState::Current {
            replace(&project.join(name), text)?;
            written.push(name.clone());
        }
    }
    Ok(written)
}

/// Removes library files of peripherals that are gone, if they are as generated.
fn remove_unused(project: &Path, files: &[(String, String)]) {
    for name in OPTIONAL {
        let path = project.join(name);
        if files.iter().all(|(used, _)| used != name) && fs::read_to_string(&path).is_ok_and(|text| is_sealed(&text)) {
            let _ = fs::remove_file(path);
        }
    }
}

/// Whether a file counts as a hardware source of the system.
pub(super) fn is_hardware(name: &str) -> bool {
    let low = name.to_ascii_lowercase();
    [".v", ".sv", ".vh", ".svh", ".inc"].iter().any(|ext| low.ends_with(ext)) && !crate::engine::is_tb_name(name) && name != ID_FILE
}

/// Copies all hardware sources into a folder. Returns the names of those to compile.
pub fn copy_sources(project: &Path, to: &Path) -> Result<Vec<String>, String> {
    let failed = |e: io::Error| format!("Cannot copy the sources of {}: {e}", project.display());
    let mut names = Vec::new();
    for entry in fs::read_dir(project).map_err(failed)? {
        let path = entry.map_err(failed)?.path();
        let name = path.file_name().unwrap_or_default().to_string_lossy().to_string();
        if path.is_file() && (is_hardware(&name) || name == ID_FILE) {
            fs::copy(&path, to.join(&name)).map_err(failed)?;
            let low = name.to_ascii_lowercase();
            if low.ends_with(".v") || low.ends_with(".sv") {
                names.push(name);
            }
        }
    }
    Ok(names)
}

/// The first 8 bytes of SHA-256 over all hardware sources, without testbenches and `ff_system_id.v`.
pub fn source_hash(project: &Path) -> Result<[u8; 8], String> {
    let failed = |e: io::Error| format!("Cannot read {}: {e}", project.display());
    let mut sources = BTreeMap::new();
    for entry in fs::read_dir(project).map_err(failed)? {
        let path = entry.map_err(failed)?.path();
        let name = path.file_name().unwrap_or_default().to_string_lossy().to_string();
        if path.is_file() && is_hardware(&name) {
            let mut bytes = fs::read(&path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
            bytes.retain(|b| *b != b'\r');
            sources.insert(name, bytes);
        }
    }
    Ok(hash_sources(sources))
}

/// The first 8 bytes of SHA-256 over the names and contents of these files.
pub(super) fn hash_sources(sources: BTreeMap<String, Vec<u8>>) -> [u8; 8] {
    let mut hash = Sha256::new();
    for (name, bytes) in sources {
        hash.update(format!("{name} {}\n", bytes.len()));
        hash.update(bytes);
    }
    hash.finalize()[..8].try_into().expect("SHA-256 is 32 bytes")
}

/// Writes `ff_system_id.v` for the sources as they are now and returns their hash.
pub fn refresh_id(project: &Path, s: &System) -> Result<[u8; 8], String> {
    let hash = source_hash(project)?;
    let (path, text) = (project.join(ID_FILE), id_file(s, hash));
    if file_state(&path, &text) != FileState::Current {
        replace(&path, &text)?;
    }
    Ok(hash)
}

// ---- constraints

/// What one line of a pin file says.
#[derive(Default)]
struct Line {
    ports: Vec<String>,
    /// Port and package pin.
    places: Vec<(String, String)>,
    clock: Option<String>,
}

fn quoted_after(text: &str, word: &str) -> Vec<String> {
    let mut out = Vec::new();
    let upper = text.to_ascii_uppercase();
    for (at, _) in upper.match_indices(word) {
        let rest = text[at + word.len()..].trim_start();
        if let Some(value) = rest.strip_prefix('"').and_then(|r| r.split_once('"')) {
            out.push(value.0.to_string());
        }
    }
    out
}

fn parse_line(ext: &str, line: &str) -> Line {
    let text = line.split('#').next().unwrap_or("");
    let mut out = Line::default();
    if ext == "pcf" {
        let words = text.split_whitespace().collect::<Vec<_>>();
        match words[..] {
            ["set_io", .., port, pin] => {
                out.ports.push(port.into());
                out.places.push((port.into(), pin.into()));
            }
            ["set_frequency", port, ..] => out.clock = Some(port.into()),
            _ => {}
        }
    } else {
        let text = text.split("//").next().unwrap_or("");
        let (named, sites) = (quoted_after(text, "COMP "), quoted_after(text, "SITE "));
        out.places = named.iter().cloned().zip(sites).collect();
        out.ports = named;
        let ports = quoted_after(text, "PORT ");
        if text.trim_start().to_ascii_uppercase().starts_with("FREQUENCY") {
            out.clock = ports.first().cloned();
        } else {
            out.ports.extend(ports);
        }
    }
    out
}

/// The name of each bit of a port in a pin file.
pub fn bits(p: &UserPort) -> Vec<String> {
    if width(p) == 1 && p.lsb == 0 {
        return vec![p.name.clone()];
    }
    (p.msb.min(p.lsb)..=p.msb.max(p.lsb)).map(|i| format!("{}[{i}]", p.name)).collect()
}

fn base(bit: &str) -> &str {
    bit.split('[').next().unwrap_or(bit)
}

/// The first line of a new pin file.
pub(super) fn pin_file_head(board: &BoardPreset) -> String {
    format!("# Pins of the {}\n", board.name)
}

/// Stands before a line that the user wrote for a pin that the system no longer has.
const UNUSED: &str = "# unused: ";

/// Puts lines back for pins that the system has again, unless the package pin has another use by now.
fn restore_lines(ext: &str, text: &str, others: &str, wanted: &BTreeSet<String>) -> String {
    let kept = |line: &str| line.strip_prefix(UNUSED).map(|l| parse_line(ext, l));
    let active = text.lines().chain(others.lines()).flat_map(|l| parse_line(ext, l).places).collect::<Vec<_>>();
    let mut used = active.iter().map(|(_, pin)| pin.to_ascii_uppercase()).collect::<BTreeSet<_>>();
    let mut back = BTreeSet::new();
    for (port, pin) in text.lines().filter_map(kept).flat_map(|l| l.places) {
        if wanted.contains(&port) && active.iter().all(|(p, _)| *p != port) && !back.contains(&port) && used.insert(pin.to_ascii_uppercase()) {
            back.insert(port);
        }
    }
    text.split_inclusive('\n').map(|line| match kept(line) {
        Some(l) if !l.ports.is_empty() && l.ports.iter().all(|p| back.contains(p)) => &line[UNUSED.len()..],
        _ => line,
    }).collect()
}

/// The pin file after a change of the system. Only lines of ports that the system created and no
/// longer has are changed: those that Studio wrote for LEDs are removed, and the user's become
/// comments. Only missing board pins are added. `others` is the text of any other pin file in the
/// project.
pub(super) fn constraint_text(
    ext: &str, old: &str, others: &str, board: &BoardPreset, old_ports: &[String], pins: &[Pin],
) -> Result<String, String> {
    let new = top_ports(pins);
    let wanted = new.iter().flat_map(bits).collect::<BTreeSet<_>>();
    let gone = |bit: &str| old_ports.iter().any(|p| p == base(bit)) && !wanted.contains(bit);
    let leds = board.leds.split(',').collect::<Vec<_>>();
    let on_its_led = |bit: &str, pin: &str| {
        let index = bit.split_once('[').map_or(Some(0), |(_, i)| i.trim_end_matches(']').parse().ok());
        index.and_then(|i: usize| leds.get(i)).is_some_and(|led| led.eq_ignore_ascii_case(pin))
    };
    let by_studio = old.lines().flat_map(|l| parse_line(ext, l).places).filter(|(bit, pin)| on_its_led(bit, pin))
        .map(|(bit, _)| bit).collect::<BTreeSet<_>>();
    let mut text = String::new();
    for line in old.split_inclusive('\n') {
        let parsed = parse_line(ext, line);
        if parsed.ports.is_empty() || !parsed.ports.iter().all(|p| gone(p)) {
            text += line;
            continue;
        }
        // x and x[0] are the same pin when a port gets or loses its other bits.
        let renamed = parsed.ports.iter().map(|old| {
            let other = if old.contains('[') { base(old).to_string() } else { format!("{old}[0]") };
            (wanted.contains(&other) && (old.ends_with("[0]") || !old.contains('['))).then_some((old, other))
        }).collect::<Option<Vec<_>>>();
        if let Some(names) = renamed {
            let (old, other) = &names[0];
            text += &line.replace(old.as_str(), other);
        } else if !parsed.ports.iter().all(|p| by_studio.contains(p)) {
            text += UNUSED;
            text += line;
        }
    }
    let mut text = restore_lines(ext, &text, others, &wanted);

    let known = text.lines().chain(others.lines()).map(|l| parse_line(ext, l)).collect::<Vec<_>>();
    let placed = |port: &str| known.iter().any(|l| l.places.iter().any(|(p, _)| p == port));
    let mut add = String::new();
    let mut place = |port: &str, pin: &str, io: &str| {
        if placed(port) {
            return;
        }
        let _ = match ext {
            "pcf" => writeln!(add, "set_io {port} {pin}"),
            _ => writeln!(add, "LOCATE COMP \"{port}\" SITE \"{pin}\";\nIOBUF PORT \"{port}\" IO_TYPE={io};"),
        };
    };
    let (rx, tx) = (board.uart_rx.ok_or("The board table has no receive pin.")?, board.uart_tx.ok_or("The board table has no transmit pin.")?);
    place("clk", board.clk_pin, board.clk_iostd);
    place("uart_rx", rx, board.uart_io);
    place("uart_tx", tx, board.uart_io);
    for p in pins.iter().filter(|p| p.leds) {
        for (bit, pin) in bits(&p.port).iter().zip(board.leds.split(',')) {
            place(bit, pin, board.led_iostd);
        }
    }
    if known.iter().all(|l| l.clock.as_deref() != Some("clk")) {
        let _ = match ext {
            "pcf" => writeln!(add, "set_frequency clk {}", board.clk_mhz),
            _ => writeln!(add, "FREQUENCY PORT \"clk\" {} MHz;", board.clk_mhz),
        };
    }
    if !add.is_empty() {
        if !text.is_empty() && !text.ends_with('\n') {
            text.push('\n');
        }
        text += &if text.contains("\r\n") { add.replace('\n', "\r\n") } else { add };
    }

    let mut used: BTreeMap<String, String> = BTreeMap::new();
    for (port, pin) in text.lines().chain(others.lines()).flat_map(|l| parse_line(ext, l).places) {
        if let Some(other) = used.insert(pin.to_ascii_uppercase(), port.clone()) {
            if other != port && (wanted.contains(&other) || wanted.contains(&port)) {
                return Err(format!("Pin {pin} is assigned to both {other} and {port}. Change one of them in the Pin planner."));
            }
        }
    }
    Ok(text)
}

/// The names of the project's pin files.
fn pin_files(project: &Path, ext: &str) -> Result<Vec<String>, String> {
    let mut files = fs::read_dir(project).map_err(|e| format!("Cannot read {}: {e}", project.display()))?.flatten()
        .filter(|e| e.path().is_file()).map(|e| e.file_name().to_string_lossy().to_string())
        .filter(|n| n.to_ascii_lowercase().ends_with(&format!(".{ext}"))).collect::<Vec<_>>();
    files.sort();
    Ok(files)
}

/// The port bits that have a package pin.
pub fn placed_pins(project: &Path, s: &System) -> Result<BTreeSet<String>, String> {
    let ext = constraints_ext(s.board()?.flow);
    let mut placed = BTreeSet::new();
    for name in pin_files(project, ext)? {
        let text = fs::read_to_string(project.join(&name)).map_err(|e| format!("Cannot read {name}: {e}"))?;
        placed.extend(text.lines().flat_map(|line| parse_line(ext, line).places).map(|(port, _)| port));
    }
    Ok(placed)
}

/// Keeps the pins that the user chose for a peripheral when its name changes. `blocks` has the new names.
pub fn rename_pins(project: &Path, old: &System, new: &System, blocks: &Blocks) -> Result<(), String> {
    let mut names = BTreeMap::new();
    for pin in pins(new, blocks)? {
        let now = new.peripherals.iter().find(|p| p.name == pin.block).expect("a pin belongs to a block");
        if let Some(before) = old.peripherals.iter().find(|p| p.slot == now.slot && p.name != now.name) {
            names.insert(format!("{}{}", before.name, &pin.port.name[now.name.len()..]), pin.port.name);
        }
    }
    if names.is_empty() {
        return Ok(());
    }
    let ext = constraints_ext(new.board()?.flow);
    for file in pin_files(project, ext)? {
        let path = project.join(&file);
        let old = fs::read_to_string(&path).map_err(|e| format!("Cannot read {file}: {e}"))?;
        let mut text = String::new();
        for line in old.split_inclusive('\n') {
            match parse_line(ext, line.strip_prefix(UNUSED).unwrap_or(line)).ports.iter().find_map(|port| names.get_key_value(base(port))) {
                Some((before, now)) => text += &line.replace(before.as_str(), now),
                None => text += line,
            }
        }
        if text != old {
            replace(&path, &text)?;
        }
    }
    Ok(())
}

/// The project's pin file and its new text, or None if nothing changes.
fn constraints(project: &Path, top: &str, s: &System, old_ports: &[String], pins: &[Pin]) -> Result<Option<(String, String)>, String> {
    let board = s.board()?;
    let ext = constraints_ext(board.flow);
    let mut files = pin_files(project, ext)?;
    let own = files.iter().position(|n| n.eq_ignore_ascii_case(&format!("{top}.{ext}"))).unwrap_or(0);
    let main = if files.is_empty() { format!("{top}.{ext}") } else { files.remove(own) };
    let read = |name: &String| match fs::read_to_string(project.join(name)) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(pin_file_head(board)),
        other => other.map_err(|e| format!("Cannot read {name}: {e}")),
    };
    let others = files.iter().map(read).collect::<Result<Vec<_>, _>>()?.join("\n");
    let old = read(&main)?;
    let text = constraint_text(ext, &old, &others, board, old_ports, pins).map_err(|e| format!("{main}: {e}"))?;
    Ok((text != old || !project.join(&main).exists()).then_some((main, text)))
}

// ---- all together

/// The top module of a project, from `design.cfg`.
pub fn top_name(project: &Path) -> Result<String, String> {
    crate::core::parse_cfg(&project.join("design.cfg")).get("TOP").filter(|t| !t.is_empty()).cloned()
        .ok_or_else(|| format!("{} has no TOP line. Add the name of the top module.", project.join("design.cfg").display()))
}

/// The ports of every custom block.
pub fn read_blocks(tc: &NativeToolchain, project: &Path, s: &System, cancel: &AtomicBool) -> Result<Blocks, String> {
    s.by_slot().into_iter().filter_map(|p| match &p.kind {
        Kind::Custom { file, module, .. } => {
            Some(read_block(tc, project, &p.name, file, module, cancel).map(|ports| (p.name.clone(), ports)))
        }
        _ => None,
    }).collect()
}

/// Generates every file of the project's system and updates its pin file. Returns the names of
/// the files that changed. Writes nothing if anything is wrong.
pub fn regenerate(
    tc: &NativeToolchain, project: &Path, replace_edited: bool, cancel: &AtomicBool,
) -> Result<Vec<String>, GenerateError> {
    let s = System::load(project)?;
    let blocks = read_blocks(tc, project, &s, cancel)?;
    regenerate_with(project, &s, &blocks, replace_edited)
}

/// As `regenerate`, with the block ports already known.
pub fn regenerate_with(project: &Path, s: &System, blocks: &Blocks, replace_edited: bool) -> Result<Vec<String>, GenerateError> {
    let top = top_name(project)?;
    let files = generate(&top, s, blocks)?;
    let old = fs::read_to_string(project.join(format!("{top}.v"))).unwrap_or_default();
    let pin_file = constraints(project, &top, s, &ports_in(&old), &pins(s, blocks)?)?;
    let mut written = write(project, &files, replace_edited)?;
    remove_unused(project, &files);
    if let Some((name, text)) = pin_file {
        replace(&project.join(&name), &text)?;
        written.push(name);
    }
    refresh_id(project, s)?;
    Ok(written)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::run_proc;
    use crate::workspace::BOARD_PRESETS;
    use std::path::PathBuf;

    struct Project(PathBuf);

    impl Drop for Project {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    impl Project {
        fn new(board: &str) -> (Self, System) {
            let dir = crate::engine::test_dir().unwrap();
            fs::write(dir.join("design.cfg"), "TOP=demo\n").unwrap();
            (Self(dir), System::new(preset(board)).unwrap())
        }

        fn read(&self, name: &str) -> String {
            fs::read_to_string(self.0.join(name)).unwrap()
        }

        fn snapshot(&self) -> BTreeMap<PathBuf, Vec<u8>> {
            let mut out = BTreeMap::new();
            for folder in [self.0.clone(), self.0.join("firmware")] {
                for entry in fs::read_dir(folder).into_iter().flatten().flatten().filter(|e| e.path().is_file()) {
                    out.insert(entry.path(), fs::read(entry.path()).unwrap());
                }
            }
            out
        }
    }

    fn preset(id: &str) -> &'static BoardPreset {
        BOARD_PRESETS.iter().find(|b| b.id == id).unwrap()
    }

    fn custom(module: &str) -> Kind {
        Kind::Custom { file: format!("{module}.v"), module: module.into(), registers: template_registers() }
    }

    fn user_port(name: &str, direction: &str, msb: i64) -> UserPort {
        UserPort { name: name.into(), direction: direction.into(), msb, lsb: 0 }
    }

    fn bus_ports() -> Vec<UserPort> {
        [("clk", "input", 0), ("rst", "input", 0), ("wb_cyc", "input", 0), ("wb_stb", "input", 0), ("wb_we", "input", 0),
            ("wb_adr", "input", 11), ("wb_sel", "input", 3), ("wb_dat_w", "input", 31), ("wb_dat_r", "output", 31),
            ("wb_ack", "output", 0)].map(|(name, direction, msb)| user_port(name, direction, msb)).into()
    }

    #[test]
    fn generates_the_same_twice() {
        let (p, mut s) = Project::new("ice40hx8k");
        s.add("bus", Kind::I2c).unwrap();
        let blocks = Blocks::new();
        let files = generate("demo", &s, &blocks).unwrap();
        assert_eq!(files, generate("demo", &s, &blocks).unwrap());
        assert!(!regenerate_with(&p.0, &s, &blocks, false).unwrap().is_empty());
        assert_eq!(regenerate_with(&p.0, &s, &blocks, false).unwrap(), Vec::<String>::new());
        let id = p.read(ID_FILE);
        // Git may change the line ends. That is not an edit.
        for (name, _) in &files {
            let text = p.read(name).replace('\n', "\r\n");
            fs::write(p.0.join(name), text).unwrap();
        }
        assert!(state(&p.0, &files).iter().all(|(_, state)| *state == FileState::Current));
        assert_eq!(regenerate_with(&p.0, &s, &blocks, false).unwrap(), Vec::<String>::new());
        assert_eq!(p.read(ID_FILE), id);
    }

    #[test]
    fn edited_file_is_kept() {
        let (p, mut s) = Project::new("ice40hx8k");
        let blocks = Blocks::new();
        regenerate_with(&p.0, &s, &blocks, false).unwrap();
        fs::write(p.0.join("demo.v"), p.read("demo.v").replacen("1024 clocks", "1025 clocks", 1)).unwrap();
        s.add("fan", Kind::Pwm { channels: 1, bits: 8 }).unwrap();
        let before = p.snapshot();
        assert_eq!(regenerate_with(&p.0, &s, &blocks, false), Err(GenerateError::Edited(vec!["demo.v".into()])));
        assert_eq!(p.snapshot(), before);
        let states = state(&p.0, &generate("demo", &s, &blocks).unwrap());
        let of = |name: &str| states.iter().find(|(n, _)| n == name).unwrap().1;
        assert_eq!(of("demo.v"), FileState::Edited);
        assert_eq!(of("firmware/system.h"), FileState::Outdated);
        assert_eq!(of("ff_system_pwm.v"), FileState::Missing);
        assert_eq!(of("picorv32.v"), FileState::Current);
        let written = regenerate_with(&p.0, &s, &blocks, true).unwrap();
        assert!(written.contains(&"demo.v".into()) && !written.contains(&"picorv32.v".into()), "{written:?}");
        // A user's own file with the name of a generated one is also kept.
        fs::write(p.0.join("ff_system_spi.v"), "// mine\n").unwrap();
        s.add("flash", Kind::Spi).unwrap();
        assert!(matches!(regenerate_with(&p.0, &s, &blocks, false), Err(GenerateError::Edited(_))));
        assert_eq!(p.read("ff_system_spi.v"), "// mine\n");
    }

    #[test]
    fn pins_follow_a_new_name() {
        let (p, mut s) = Project::new("ice40hx8k");
        s.add("fan", Kind::Pwm { channels: 2, bits: 8 }).unwrap();
        s.add("fan_b", Kind::Pwm { channels: 1, bits: 8 }).unwrap();
        regenerate_with(&p.0, &s, &Blocks::new(), false).unwrap();
        fs::write(p.0.join("demo.pcf"), p.read("demo.pcf") + "set_io fan_pins[0] T1\nset_io -pullup yes fan_pins[1] T2\nset_io fan_b_pins T3\n").unwrap();
        assert!(["fan_pins[1]", "fan_b_pins", "clk"].iter().all(|pin| placed_pins(&p.0, &s).unwrap().contains(*pin)));
        let mut new = s.clone();
        new.peripherals[1].name = "motor".into();
        rename_pins(&p.0, &s, &new, &Blocks::new()).unwrap();
        regenerate_with(&p.0, &new, &Blocks::new(), false).unwrap();
        let pins = p.read("demo.pcf");
        for line in ["set_io motor_pins[0] T1\n", "set_io -pullup yes motor_pins[1] T2\n", "set_io fan_b_pins T3\n"] {
            assert!(pins.contains(line), "{pins}");
        }
        assert!(!pins.contains("fan_pins"), "{pins}");
    }

    #[test]
    fn unused_library_files_are_removed() {
        let (p, mut s) = Project::new("ice40hx8k");
        s.add("flash", Kind::Spi).unwrap();
        s.add("sensor", Kind::I2c).unwrap();
        regenerate_with(&p.0, &s, &Blocks::new(), false).unwrap();
        fs::write(p.0.join("ff_system_i2c.v"), "// changed\n").unwrap();
        s.peripherals.truncate(1);
        regenerate_with(&p.0, &s, &Blocks::new(), false).unwrap();
        assert!(!p.0.join("ff_system_spi.v").exists());
        assert_eq!(p.read("ff_system_i2c.v"), "// changed\n");
    }

    #[test]
    fn constraints_keep_user_lines() {
        for (board, pin, own) in [
            ("ice40hx8k", "set_io -pullup yes buttons_pins[0] N1 # S1\r\n", "# my board\r\nset_io spare P1\r\n"),
            ("ulx3s", "LOCATE COMP \"buttons_pins[0]\" SITE \"R1\"; # S1\r\nIOBUF PORT \"buttons_pins[0]\" PULLMODE=UP;\r\n",
                "// my board\r\nLOCATE COMP \"spare\" SITE \"T1\";\r\n"),
        ] {
            let (p, mut s) = Project::new(board);
            let name = format!("demo.{}", constraints_ext(preset(board).flow));
            let blocks = Blocks::new();
            fs::write(p.0.join(&name), own).unwrap();
            s.add("buttons", Kind::Gpio { width: 2 }).unwrap();
            regenerate_with(&p.0, &s, &blocks, false).unwrap();
            let text = p.read(&name);
            assert!(text.starts_with(own) && !text.replace("\r\n", "").contains('\n'), "{text}");
            for port in ["clk", "uart_rx", "uart_tx", "leds_out[0]", "leds_out[7]"] {
                assert!(text.contains(port), "{port} in {text}");
            }
            assert!(!text.contains("buttons"), "the user chooses these: {text}");
            fs::write(p.0.join(&name), text.clone() + pin).unwrap();

            // Another peripheral does not touch these lines.
            s.add("fan", Kind::Pwm { channels: 1, bits: 8 }).unwrap();
            regenerate_with(&p.0, &s, &blocks, false).unwrap();
            assert_eq!(p.read(&name), text.clone() + pin);
            // One pin is called buttons_pins, without an index.
            s.peripherals[1].kind = Kind::Gpio { width: 1 };
            regenerate_with(&p.0, &s, &blocks, false).unwrap();
            assert_eq!(p.read(&name), text.clone() + &pin.replace("buttons_pins[0]", "buttons_pins"));
            s.peripherals[1].kind = Kind::Gpio { width: 2 };
            regenerate_with(&p.0, &s, &blocks, false).unwrap();
            assert_eq!(p.read(&name), text.clone() + pin);
            // Its own lines go with it, in place. The user chose them, so they stay as comments.
            s.peripherals.remove(1);
            regenerate_with(&p.0, &s, &blocks, false).unwrap();
            assert_eq!(p.read(&name), text.clone() + &pin.split_inclusive('\n').map(|l| format!("# unused: {l}")).collect::<String>());

            // The LEDs move to another block.
            s.peripherals[0].board_leds = None;
            s.peripherals[1].board_leds = Some("pins".into());
            regenerate_with(&p.0, &s, &blocks, false).unwrap();
            let moved = p.read(&name);
            assert!(moved.starts_with(own) && !moved.contains("leds_out") && moved.contains("fan_pins"), "{moved}");
            // A second claim of a pin names both, and changes nothing.
            let led = preset(board).leds.split(',').next().unwrap();
            let claim = if board == "ulx3s" { format!("LOCATE COMP \"other\" SITE \"{led}\";\n") } else { format!("set_io other {led}\n") };
            fs::write(p.0.join(&name), &claim).unwrap();
            let before = p.snapshot();
            let error = regenerate_with(&p.0, &s, &blocks, false).unwrap_err().to_string();
            assert!(error.contains("other") && error.contains("fan_pins") && error.contains(led), "{error}");
            assert_eq!(p.snapshot(), before);
        }
    }

    #[test]
    fn block_errors() {
        let mut good = bus_ports();
        assert_eq!(check_block("fade", &good).unwrap(), BlockPorts::default());
        good.extend([user_port("irq", "output", 0), user_port("sda", "inout", 0), user_port("led", "output", 7)]);
        let found = check_block("fade", &good).unwrap();
        assert!(found.irq);
        assert_eq!(found.pins.iter().map(|p| p.name.as_str()).collect::<Vec<_>>(), ["sda", "led"]);
        let without = good.iter().filter(|p| p.name != "wb_ack").cloned().collect::<Vec<_>>();
        let changed = |name: &str, port: UserPort| good.iter().map(|p| if p.name == name { port.clone() } else { p.clone() }).collect::<Vec<_>>();
        let extra = good.iter().cloned().chain([user_port("wb_extra", "input", 0)]).collect::<Vec<_>>();
        for (ports, part) in [
            (without, "fade: the module has no port wb_ack"),
            (changed("wb_dat_r", user_port("wb_dat_r", "output", 7)), "fade: port wb_dat_r must be output [31:0], not output [7:0]"),
            (changed("wb_we", user_port("wb_we", "output", 0)), "fade: port wb_we must be input"),
            (changed("irq", user_port("irq", "output", 1)), "fade: port irq must be a 1-bit output"),
            (extra, "fade: port wb_extra is not part of the bus"),
        ] {
            let error = check_block("fade", &ports).unwrap_err();
            assert!(error.contains(part), "{part:?} not in {error:?}");
        }
    }

    #[test]
    fn clashing_ports_are_refused() {
        let mut s = System::new(preset("ice40hx8k")).unwrap();
        s.peripherals.clear();
        s.add("a", custom("one")).unwrap();
        s.add("a_b", custom("two")).unwrap();
        let pins = |name: &str| BlockPorts { pins: vec![user_port(name, "output", 0)], irq: false };
        let blocks = Blocks::from([("a".into(), pins("b_c")), ("a_b".into(), pins("c"))]);
        let error = generate("demo", &s, &blocks).unwrap_err();
        assert!(error.contains("a_b_c") && error.contains("a_b."), "{error}");
        let blocks = Blocks::from([("a".into(), pins("b")), ("a_b".into(), pins("c"))]);
        assert!(generate("demo", &s, &blocks).unwrap_err().contains("The pin a_b of a"));
        for name in ["one", "picorv32", "ff_x", "tb_x", "wire", "ONE"] {
            assert!(generate(name, &s, &blocks).is_err(), "{name}");
        }
    }

    /// The names that a generated file declares in its module.
    fn declared(text: &str) -> BTreeSet<String> {
        let mut names = BTreeSet::new();
        for line in text.lines() {
            let words = line.split(['(', ';']).next().unwrap().split_whitespace().collect::<Vec<_>>();
            let skip = words.iter().take_while(|w| ["input", "output", "wire", "reg", "integer", "event", "task"].contains(w)).count();
            if skip > 0 {
                let list = words[skip..].join(" ");
                let list = list.strip_prefix('[').and_then(|l| l.split_once(']')).map_or(list.as_str(), |(_, l)| l);
                names.extend(list.split(',').map(|n| n.split('=').next().unwrap().trim().to_string()).filter(|n| valid(n)));
            }
        }
        names
    }

    fn valid(name: &str) -> bool {
        crate::engine::valid_identifier(name) && !crate::engine::is_keyword(name) && !name.starts_with("ff_")
    }

    #[test]
    fn names_inside_generated_files_are_refused() {
        let mut s = System::new(preset("ice40hx8k")).unwrap();
        s.peripherals.clear();
        let files = generate("demo", &s, &Blocks::new()).unwrap();
        let text = |name: &str| &files.iter().find(|(n, _)| n == name).unwrap().1;
        let (top, bench) = (declared(text("demo.v")), declared(text("tb_demo.v")));
        assert!(["irq", "wb_cyc", "wb_dat_r"].iter().all(|n| top.contains(*n)), "{top:?}");
        assert!(["expect_text", "waiting_for", "rx"].iter().all(|n| bench.contains(*n)), "{bench:?}");
        for name in top.iter().map(String::as_str).chain(["uart_rx", "uart_tx"]) {
            let mut s = s.clone();
            assert!(s.add(name, Kind::Uart).is_err_and(|e| e.contains("reserved") && e.contains(name)), "{name}");
        }
        // The virtual board has the last three.
        for name in top.iter().chain(&bench).map(String::as_str).chain(["gpio_in", "send_byte", "rx_byte"]) {
            let Some((block, port)) = name.split_once('_') else { continue };
            let mut s = s.clone();
            let blocks = Blocks::from([(block.into(), BlockPorts { pins: vec![user_port(port, "output", 0)], irq: false })]);
            let error = s.add(block, custom("mine")).and_then(|_| generate("demo", &s, &blocks)).expect_err(name);
            assert!(error.contains(name) || error.contains("reserved"), "{error}");
        }
        s.add("gpio", Kind::Gpio { width: 8 }).unwrap();
        assert!(generate("demo", &s, &Blocks::new()).is_ok());
    }

    #[test]
    fn a_block_in_a_testbench_file_is_refused() {
        let mut s = System::new(preset("ice40hx8k")).unwrap();
        s.add("lamp", custom("led_test")).unwrap();
        let blocks = Blocks::from([("lamp".into(), BlockPorts::default())]);
        let error = generate("demo", &s, &blocks).unwrap_err();
        assert!(error.contains("lamp") && error.contains("led_test.v") && error.contains("testbench"), "{error}");
    }

    #[test]
    fn unused_pins_come_back() {
        for (board, pins) in [
            ("ice40hx8k", ["set_io io_pins[2] N1\r\n", "set_io -pullup yes io_pins[3] N2 # door\r\n", "set_io io_pins[1] N3\r\n"]),
            ("ulx3s", ["LOCATE COMP \"io_pins[2]\" SITE \"R1\";\r\nIOBUF PORT \"io_pins[2]\" IO_TYPE=LVCMOS33;\r\n",
                "LOCATE COMP \"io_pins[3]\" SITE \"T1\"; IOBUF PORT \"io_pins[3]\" PULLMODE=UP; # door\r\n",
                "LOCATE COMP \"io_pins[1]\" SITE \"U1\";\r\n"]),
        ] {
            let (p, mut s) = Project::new(board);
            let name = format!("demo.{}", constraints_ext(preset(board).flow));
            let update = |s: &System| { regenerate_with(&p.0, s, &Blocks::new(), false).unwrap(); p.read(&name) };
            s.add("io", Kind::Gpio { width: 4 }).unwrap();
            let chosen = update(&s).replace('\n', "\r\n") + &pins.concat();
            fs::write(p.0.join(&name), &chosen).unwrap();
            // A drag over the width passes all values between.
            for width in [3, 2, 3, 2] {
                s.peripherals[1].kind = Kind::Gpio { width };
                update(&s);
            }
            let text = p.read(&name);
            assert_eq!(placed_pins(&p.0, &s).unwrap().iter().filter(|b| b.starts_with("io_")).collect::<Vec<_>>(), ["io_pins[1]"]);
            assert!(text.contains("N2 # door") || text.contains("PULLMODE=UP; # door"), "{text}");
            s.peripherals[1].kind = Kind::Gpio { width: 4 };
            assert_eq!(update(&s), chosen);

            // Also when the block is removed and added again, or renamed in between.
            let io = s.peripherals.remove(1);
            assert!(update(&s).contains("# door"));
            assert!(placed_pins(&p.0, &s).unwrap().iter().all(|b| !b.starts_with("io_")));
            s.peripherals.push(io);
            assert_eq!(update(&s), chosen);
            s.peripherals[1].kind = Kind::Gpio { width: 2 };
            update(&s);
            let mut new = s.clone();
            new.peripherals[1].name = "door".into();
            rename_pins(&p.0, &s, &new, &Blocks::new()).unwrap();
            new.peripherals[1].kind = Kind::Gpio { width: 4 };
            assert_eq!(update(&new), chosen.replace("io_pins", "door_pins"));

            // A pin that something else uses by now stays where it is.
            new.peripherals[1].kind = Kind::Gpio { width: 2 };
            let other = if board == "ulx3s" { "LOCATE COMP \"other\" SITE \"R1\";\r\n" } else { "set_io other N1\r\n" };
            let text = update(&new) + other;
            fs::write(p.0.join(&name), &text).unwrap();
            new.peripherals[1].kind = Kind::Gpio { width: 4 };
            update(&new);
            let placed = placed_pins(&p.0, &new).unwrap();
            assert!(placed.contains("door_pins[3]") && !placed.contains("door_pins[2]"), "{placed:?}");
        }
    }

    #[test]
    fn wide_and_missing_led_ports_are_refused() {
        let mut s = System::new(preset("ice40hx8k")).unwrap();
        s.peripherals.clear();
        s.add("fade", custom("fade")).unwrap();
        s.peripherals[0].board_leds = Some("led".into());
        for (direction, msb, ok) in [("output", 7, true), ("output", 8, false), ("input", 7, false)] {
            let blocks = Blocks::from([("fade".into(), BlockPorts { pins: vec![user_port("led", direction, msb)], irq: true })]);
            assert_eq!(generate("demo", &s, &blocks).is_ok(), ok, "{direction} {msb}");
        }
        let error = generate("demo", &s, &Blocks::from([("fade".into(), BlockPorts::default())])).unwrap_err();
        assert!(error.contains("no port led"), "{error}");
    }

    #[test]
    fn source_hash_covers_hardware_only() {
        let (p, s) = Project::new("ice40hx8k");
        regenerate_with(&p.0, &s, &Blocks::new(), false).unwrap();
        let hash = source_hash(&p.0).unwrap();
        for name in ["tb_mine.v", "firmware.hex", "notes.txt", "firmware/main.c", ID_FILE] {
            fs::write(p.0.join(name), "changed").unwrap();
        }
        assert_eq!(source_hash(&p.0).unwrap(), hash);
        fs::write(p.0.join("extra.v"), "module extra; endmodule\r\n").unwrap();
        let more = source_hash(&p.0).unwrap();
        assert_ne!(more, hash);
        fs::write(p.0.join("extra.v"), "module extra; endmodule\n").unwrap();
        assert_eq!(source_hash(&p.0).unwrap(), more);
        assert_eq!(refresh_id(&p.0, &s).unwrap(), more);
        let number = format!("64'h{:016x}", u64::from_le_bytes(more));
        assert!(p.read(ID_FILE).contains(&number));
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn blocks_are_read_from_their_files() {
        let tc = NativeToolchain::detect(Path::new("..")).unwrap();
        let (p, _) = Project::new("ice40hx8k");
        let project = p.0.join("my projekt ž");
        fs::create_dir(&project).unwrap();
        let read = |text: &str, module: &str| {
            fs::write(project.join("fade.v"), text).unwrap();
            read_block(&tc, &project, "lamp", "fade.v", module, &AtomicBool::new(false))
        };
        let good = block_template("fade");
        let ports = read(&good, "fade").unwrap();
        assert!(ports.irq);
        assert_eq!((ports.pins[0].name.as_str(), ports.pins[0].msb), ("out", 7));
        // A module that uses another file, a memory file and an include.
        fs::write(project.join("table.hex"), "00\n").unwrap();
        fs::write(project.join("sizes.vh"), "`define SIZE 4\n").unwrap();
        let larger = good.replace("    reg run;", "    reg run;\n`include \"sizes.vh\"\n    reg [7:0] table_ [0:`SIZE-1];\n    \
            initial $readmemh(\"table.hex\",table_);\n    other helper(.clk(clk));");
        assert_eq!(read(&larger, "fade").unwrap(), ports);
        let error = read(&good.replace("reg run;", "reg run"), "fade").unwrap_err();
        assert!(error.starts_with("lamp: ") && error.contains("fade.v:"), "{error}");
        let error = read(&good, "fada").unwrap_err();
        assert!(error.contains("no module fada") && error.contains("fade"), "{error}");
        let error = read(&good.replace("wb_ack", "ack"), "fade").unwrap_err();
        assert!(error.contains("lamp: the module has no port wb_ack"), "{error}");
        fs::remove_file(project.join("fade.v")).unwrap();
        let error = read_block(&tc, &project, "lamp", "fade.v", "fade", &AtomicBool::new(false)).unwrap_err();
        assert!(error.contains("fade.v"), "{error}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn generated_systems_elaborate() {
        let tc = NativeToolchain::detect(Path::new("..")).unwrap();
        let kinds = [Kind::Gpio { width: 1 }, Kind::Gpio { width: 32 }, Kind::Uart, Kind::Spi, Kind::I2c,
            Kind::Pwm { channels: 1, bits: 8 }, Kind::Pwm { channels: 8, bits: 16 }, custom("block")];
        let mut systems = Vec::new();
        for (i, board) in ["ice40hx8k", "ulx3s"].into_iter().enumerate() {
            let new = System::new(preset(board)).unwrap();
            let mut empty = new.clone();
            empty.peripherals.clear();
            let mut twice = empty.clone();
            for (n, kind) in kinds.iter().enumerate() {
                let _ = twice.add(&format!("x{n}"), kind.clone());
                if n != 1 {
                    let _ = twice.add(&format!("y{n}"), kind.clone());
                }
            }
            assert_eq!(twice.peripherals.len(), 15);
            let mut options = new.clone();
            options.cpu = Cpu { mul_div: true, fast_shift: true };
            options.memory_kb = System::memory_sizes(board)[0];
            options.test = vec![TestStep::Expect("Hi \"%d\" ž".into()), TestStep::Send("a".into())];
            let mut lamp = empty.clone();
            lamp.add("lamp", custom("block")).unwrap();
            lamp.peripherals[0].board_leds = Some("out".into());
            let mut far = empty.clone();
            far.add("bright", Kind::Pwm { channels: 3, bits: 9 }).unwrap();
            far.peripherals[0].slot = 15;
            far.peripherals[0].board_leds = Some("pins".into());
            far.memory_kb = *System::memory_sizes(board).last().unwrap();
            systems.extend([new, empty, twice, options, lamp, far].map(|s| (i, s)));
        }
        assert_eq!(systems.len(), 12);
        for (n, (_, s)) in systems.iter().enumerate() {
            let (p, _) = Project::new(&s.board);
            fs::write(p.0.join("block.v"), block_template("block")).unwrap();
            fs::write(p.0.join("firmware.hex"), "0000006f\n").unwrap();
            s.save(&p.0).unwrap();
            regenerate(&tc, &p.0, false, &AtomicBool::new(false)).unwrap();
            let sources = fs::read_dir(&p.0).unwrap().flatten().map(|e| e.file_name().into_string().unwrap())
                .filter(|f| f.ends_with(".v")).collect::<Vec<_>>();
            let mut icarus = tc.cmd(tc.iverilog.as_ref().unwrap());
            icarus.current_dir(&p.0).args(["-g2012", "-Wall", "-Wno-timescale", "-s", "tb_demo", "-o", "sim.vvp"]).args(&sources);
            let out = run_proc(icarus, None, None, &mut |_| {});
            let about = out.output.lines().filter(|l| !l.contains("picorv32.v")).collect::<Vec<_>>();
            assert!(out.success() && about.is_empty(), "system {n}: {about:#?} {:?} {}", out.end, out.output);
            let synthesis = sources.iter().filter(|f| *f != "tb_demo.v").cloned().collect::<Vec<_>>().join(" ");
            let mut yosys = tc.standalone_cmd(tc.synth.as_ref().unwrap());
            yosys.current_dir(&p.0).args(["-p", &format!("read_verilog {synthesis}; hierarchy -check -top demo; proc; check -assert")]);
            let out = run_proc(yosys, None, None, &mut |_| {});
            let warnings = out.output.lines().filter(|l| l.contains("Warning: ") && !l.contains("picorv32.v"))
                .filter(|l| !l.contains("limited support for tri-state")).collect::<Vec<_>>();
            assert!(out.success() && warnings.is_empty(), "system {n}: {warnings:#?} {}", &out.output[out.output.len().saturating_sub(500)..]);
        }
    }
}
