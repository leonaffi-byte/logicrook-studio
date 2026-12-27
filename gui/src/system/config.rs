// SPDX-License-Identifier: MPL-2.0
//! The system description: what it may contain, its addresses, and the hash programs rely on.

use crate::workspace::{BoardPreset, BOARD_PRESETS};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs, path::Path};

pub const FILE: &str = "system.json";
pub const VERSION: u32 = 1;
pub const SLOTS: u8 = 16;
pub const SLOT_BASE: u32 = 0x1000_0000;
pub const SLOT_SIZE: u32 = 0x1000;

const NAME_LENGTH: usize = 32;
/// Also the names that the generated top module uses itself.
const RESERVED: &[&str] = &["picorv32", "system", "uart", "clk", "main", "irq", "uart_rx", "uart_tx"];
const C_KEYWORDS: &[&str] = &[
    "auto", "break", "case", "char", "const", "continue", "default", "do", "double", "else", "enum",
    "extern", "float", "for", "goto", "if", "inline", "int", "long", "register", "restrict", "return",
    "short", "signed", "sizeof", "static", "struct", "switch", "typedef", "union", "unsigned", "void",
    "volatile", "while", "asm", "typeof", "bool", "true", "false", "nullptr", "constexpr", "alignas",
    "alignof", "static_assert", "thread_local",
];

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct System {
    pub version: u32,
    pub board: String,
    pub clock_hz: u64,
    pub memory_kb: u32,
    pub cpu: Cpu,
    pub peripherals: Vec<Peripheral>,
    /// Keys to send and text to expect in the generated testbench.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub test: Vec<TestStep>,
}

#[derive(Serialize, Deserialize, Clone, Debug, Default, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Cpu {
    pub mul_div: bool,
    pub fast_shift: bool,
}

/// The slot is stored, so adding or removing another peripheral never moves this one.
#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
pub struct Peripheral {
    pub slot: u8,
    pub name: String,
    /// The output port that drives the board's LEDs.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub board_leds: Option<String>,
    #[serde(flatten)]
    pub kind: Kind,
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum Kind {
    Gpio { width: u32 },
    Uart,
    Spi,
    I2c,
    Pwm { channels: u32, bits: u32 },
    Custom { file: String, module: String, registers: Vec<Register> },
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Register {
    pub name: String,
    pub offset: u32,
    pub access: Access,
}

#[derive(Serialize, Deserialize, Clone, Copy, Debug, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Access {
    Read,
    Write,
    ReadWrite,
}

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum TestStep {
    Expect(String),
    Send(String),
}

impl Kind {
    pub fn label(&self) -> &'static str {
        match self {
            Self::Gpio { .. } => "GPIO",
            Self::Uart => "UART",
            Self::Spi => "SPI",
            Self::I2c => "I2C",
            Self::Pwm { .. } => "PWM",
            Self::Custom { .. } => "Custom",
        }
    }

    pub fn registers(&self) -> Vec<Register> {
        use Access::*;
        let named = |list: &[(&str, Access)]| -> Vec<Register> {
            list.iter().zip((0..).step_by(4))
                .map(|((name, access), offset)| Register { name: name.to_string(), offset, access: *access })
                .collect()
        };
        match self {
            Self::Gpio { .. } => named(&[("out", ReadWrite), ("in", Read), ("dir", ReadWrite), ("rise", ReadWrite),
                ("fall", ReadWrite), ("events", ReadWrite)]),
            Self::Uart => named(&[("data", ReadWrite), ("status", ReadWrite), ("divider", ReadWrite), ("irq_on", ReadWrite)]),
            Self::Spi => named(&[("data", ReadWrite), ("status", ReadWrite), ("control", ReadWrite)]),
            Self::I2c => named(&[("data", ReadWrite), ("command", Write), ("status", ReadWrite), ("quarter", ReadWrite)]),
            Self::Pwm { channels, .. } => {
                let names = (0..*channels).map(|i| format!("level{i}")).collect::<Vec<_>>();
                let mut list = vec![("period", ReadWrite)];
                list.extend(names.iter().map(|n| (n.as_str(), ReadWrite)));
                let mut list = named(&list);
                list.push(Register { name: "wrapped".into(), offset: 0x24, access: ReadWrite });
                list
            }
            Self::Custom { registers, .. } => registers.clone(),
        }
    }

    /// Ports of a library peripheral that may drive the board's LEDs, with their width.
    pub fn led_ports(&self) -> Vec<(&'static str, u32)> {
        match self {
            Self::Gpio { width } => vec![("out", *width)],
            Self::Uart => vec![("tx", 1)],
            Self::Spi => vec![("sck", 1), ("mosi", 1), ("cs_n", 1)],
            Self::Pwm { channels, .. } => vec![("pins", *channels)],
            Self::I2c | Self::Custom { .. } => vec![],
        }
    }

    /// The keys of a type in the file, or None for an unknown type.
    fn keys(kind: &str) -> Option<&'static [&'static str]> {
        match kind {
            "gpio" => Some(&["width"]),
            "uart" | "spi" | "i2c" => Some(&[]),
            "pwm" => Some(&["channels", "bits"]),
            "custom" => Some(&["file", "module", "registers"]),
            _ => None,
        }
    }
}

impl Peripheral {
    pub fn base(&self) -> u32 {
        SLOT_BASE + self.slot as u32 * SLOT_SIZE
    }
}

/// A name that is valid in C and in Verilog, and reads the same in both.
fn check_name(what: &str, name: &str) -> Result<(), String> {
    let letters = name.starts_with(|c: char| c.is_ascii_lowercase())
        && name.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_');
    if !letters || name.len() > NAME_LENGTH {
        return Err(format!("{what} name \"{name}\": use 1 to {NAME_LENGTH} lower-case letters, digits and _, starting with a letter."));
    }
    Ok(())
}

fn board(id: &str) -> Result<&'static BoardPreset, String> {
    BOARD_PRESETS.iter().find(|b| b.id == id && !System::memory_sizes(id).is_empty())
        .ok_or_else(|| format!("Board \"{id}\": The System builder supports the HX8K Breakout and the ULX3S in this version."))
}

impl System {
    /// One GPIO that drives the board's LEDs.
    pub fn new(preset: &BoardPreset) -> Result<Self, String> {
        let preset = board(preset.id)?;
        let width = preset.target().led_count() as u32;
        Ok(Self {
            version: VERSION,
            board: preset.id.into(),
            clock_hz: (preset.clk_mhz * 1e6).round() as u64,
            memory_kb: if preset.id == "ulx3s" { 32 } else { 8 },
            cpu: Cpu::default(),
            peripherals: vec![Peripheral { slot: 1, name: "leds".into(), board_leds: Some("out".into()), kind: Kind::Gpio { width } }],
            test: vec![],
        })
    }

    pub fn memory_sizes(board: &str) -> &'static [u32] {
        match board {
            "ice40hx8k" => &[4, 8, 12],
            "ulx3s" => &[4, 8, 16, 32, 64],
            _ => &[],
        }
    }

    pub fn board(&self) -> Result<&'static BoardPreset, String> {
        board(&self.board)
    }

    /// The order of addresses, whatever the order in the file.
    pub fn by_slot(&self) -> Vec<&Peripheral> {
        let mut list = self.peripherals.iter().collect::<Vec<_>>();
        list.sort_by_key(|p| p.slot);
        list
    }

    pub fn exists(project: &Path) -> bool {
        project.join(FILE).is_file()
    }

    pub fn load(project: &Path) -> Result<Self, String> {
        let path = project.join(FILE);
        let text = fs::read_to_string(&path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
        Self::parse(&text).map_err(|e| format!("{}: {e}", path.display()))
    }

    pub fn parse(text: &str) -> Result<Self, String> {
        // The version comes first: a newer file may have keys this version does not know.
        let value: Value = serde_json::from_str(text).map_err(|e| e.to_string())?;
        match value.get("version").and_then(Value::as_u64) {
            Some(v) if v == VERSION as u64 => {}
            Some(v) => return Err(format!("Unsupported system version {v}. This version of Studio reads version {VERSION}.")),
            None => return Err("\"version\" is missing.".into()),
        }
        for p in value.get("peripherals").and_then(Value::as_array).into_iter().flatten() {
            let Some(fields) = p.as_object() else { continue };
            let Some(known) = fields.get("type").and_then(Value::as_str).and_then(Kind::keys) else { continue };
            if let Some(key) = fields.keys().find(|k| {
                !["slot", "name", "board_leds", "type"].contains(&k.as_str()) && !known.contains(&k.as_str())
            }) {
                let name = fields.get("name").and_then(Value::as_str).unwrap_or("?");
                return Err(format!("Peripheral \"{name}\" has the unknown key \"{key}\"."));
            }
        }
        let system: Self = serde_json::from_str(text).map_err(|e| e.to_string())?;
        system.validate()?;
        Ok(system)
    }

    /// The contents of `system.json`.
    pub fn text(&self) -> Result<String, String> {
        self.validate()?;
        Ok(serde_json::to_string_pretty(self).map_err(|e| e.to_string())? + "\n")
    }

    pub fn save(&self, project: &Path) -> Result<(), String> {
        let text = self.text()?;
        let path = project.join(FILE);
        crate::core::replace_file(&path, text).map_err(|e| format!("Cannot write {}: {e}", path.display()))
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.version != VERSION {
            return Err(format!("Unsupported system version {}.", self.version));
        }
        let preset = self.board()?;
        if self.clock_hz != (preset.clk_mhz * 1e6).round() as u64 {
            return Err(format!("Clock {} Hz: the {} runs at {} MHz.", self.clock_hz, preset.name, preset.clk_mhz));
        }
        let sizes = Self::memory_sizes(&self.board);
        if !sizes.contains(&self.memory_kb) {
            let list = sizes.iter().map(u32::to_string).collect::<Vec<_>>().join(", ");
            return Err(format!("Memory {} KB: choose {list} KB on the {}.", self.memory_kb, preset.name));
        }
        let leds = preset.target().led_count() as u32;
        let (mut slots, mut names) = (BTreeMap::new(), BTreeMap::new());
        // The C header has these names itself.
        let mut registers = ["clock_hz".to_string(), "memory_bytes".into()].into_iter()
            .chain(super::SYSTEM_REGISTERS.iter().map(|(name, ..)| format!("system_{name}")))
            .map(|name| (name, "The system")).collect::<BTreeMap<_, _>>();
        let mut led_owner = None;
        for p in &self.peripherals {
            let name = &p.name;
            check_name("Peripheral", name)?;
            if RESERVED.contains(&name.as_str()) || name.starts_with("ff_") || name.starts_with("wb_") || C_KEYWORDS.contains(&name.as_str())
                || crate::engine::is_keyword(name) {
                return Err(format!("Peripheral name \"{name}\" is reserved. Choose another name."));
            }
            if names.insert(name, ()).is_some() {
                return Err(format!("Two peripherals are named \"{name}\"."));
            }
            if !(1..SLOTS).contains(&p.slot) {
                return Err(format!("{name}: slot {} is not 1 to {}.", p.slot, SLOTS - 1));
            }
            if let Some(other) = slots.insert(p.slot, name) {
                return Err(format!("{other} and {name} both use slot {}.", p.slot));
            }
            p.validate(leds)?;
            if p.board_leds.is_some() {
                if let Some(other) = led_owner.replace(name) {
                    return Err(format!("{other} and {name} both drive the board's LEDs."));
                }
            }
            // FADE_SPEED in C: a_b + c and a + b_c would be the same name.
            for r in p.kind.registers() {
                if let Some(other) = registers.insert(format!("{name}_{}", r.name), name) {
                    return Err(format!("{other} and {name} both give a register the C name {name}_{}. Rename one.", r.name));
                }
            }
        }
        for TestStep::Expect(text) | TestStep::Send(text) in &self.test {
            if text.is_empty() || text.len() > 200 {
                return Err(format!("Test step \"{text}\": use 1 to 200 bytes of text."));
            }
        }
        Ok(())
    }

    /// Adds a peripheral in the lowest free slot and returns that slot.
    pub fn add(&mut self, name: &str, kind: Kind) -> Result<u8, String> {
        let slot = (1..SLOTS).find(|s| self.peripherals.iter().all(|p| p.slot != *s))
            .ok_or(format!("All {} slots are used. Remove a peripheral first.", SLOTS - 1))?;
        self.peripherals.push(Peripheral { slot, name: name.into(), board_leds: None, kind });
        if let Err(e) = self.validate() {
            self.peripherals.pop();
            return Err(e);
        }
        Ok(slot)
    }

    /// Covers what a compiled program relies on: a board with another hash must not run it.
    /// Names, pins, tests, files and modules are left out.
    pub fn interface_hash(&self) -> [u8; 8] {
        let mut text = format!("system {} memory {} clock {} mul_div {} fast_shift {}\n",
            self.version, self.memory_kb, self.clock_hz, self.cpu.mul_div, self.cpu.fast_shift);
        for p in self.by_slot() {
            let options = match &p.kind {
                Kind::Gpio { width } => format!("{width}"),
                Kind::Pwm { channels, bits } => format!("{channels} {bits}"),
                _ => String::new(),
            };
            text += &format!("slot {} {} {options}\n", p.slot, p.kind.label());
            let mut registers = p.kind.registers();
            registers.sort_by_key(|r| r.offset);
            for r in registers {
                text += &format!("  {} {:?}\n", r.offset, r.access);
            }
        }
        Sha256::digest(text)[..8].try_into().expect("SHA-256 is 32 bytes")
    }
}

impl Peripheral {
    fn validate(&self, leds: u32) -> Result<(), String> {
        let name = &self.name;
        match &self.kind {
            Kind::Gpio { width } if !(1..=32).contains(width) => {
                return Err(format!("{name}: a GPIO has 1 to 32 pins, not {width}."));
            }
            Kind::Pwm { channels, .. } if !(1..=8).contains(channels) => {
                return Err(format!("{name}: a PWM has 1 to 8 channels, not {channels}."));
            }
            Kind::Pwm { bits, .. } if !(8..=16).contains(bits) => {
                return Err(format!("{name}: a PWM has 8 to 16 bits, not {bits}."));
            }
            Kind::Custom { file, module, registers } => {
                let plain = !file.starts_with('.') && !file.contains(['/', '\\', ':', '"'])
                    && (file.ends_with(".v") || file.ends_with(".sv"));
                if !plain {
                    return Err(format!("{name}: \"{file}\" is not a .v or .sv file in the project folder."));
                }
                if !crate::engine::valid_identifier(module) || crate::engine::is_keyword(module) {
                    return Err(format!("{name}: \"{module}\" is not a Verilog module name."));
                }
                for (i, r) in registers.iter().enumerate() {
                    check_name(&format!("{name}: register"), &r.name)?;
                    if ["base", "slot"].contains(&r.name.as_str()) {
                        return Err(format!("{name}: register name \"{}\" is reserved. Choose another name.", r.name));
                    }
                    if r.offset % 4 != 0 || r.offset >= SLOT_SIZE {
                        return Err(format!("{name}.{}: offset 0x{:x} is not a multiple of 4 below 0x1000.", r.name, r.offset));
                    }
                    if let Some(other) = registers[..i].iter().find(|o| o.offset == r.offset || o.name == r.name) {
                        return Err(if other.name == r.name {
                            format!("{name}: two registers are named \"{}\".", r.name)
                        } else {
                            format!("{name}: {} and {} both use offset 0x{:x}.", other.name, r.name, r.offset)
                        });
                    }
                }
            }
            _ => {}
        }
        let Some(port) = &self.board_leds else { return Ok(()) };
        if matches!(self.kind, Kind::Custom { .. }) {
            // The module's ports are checked when its file is read.
            return if crate::engine::valid_identifier(port) { Ok(()) } else {
                Err(format!("{name}: \"{port}\" is not a port name."))
            };
        }
        match self.kind.led_ports().iter().find(|(p, _)| p == port) {
            None => Err(format!("{name}: {} has no output \"{port}\" for the board's LEDs.", self.kind.label())),
            Some((_, width)) if *width > leds => Err(format!("{name}: the board has {leds} LEDs, not {width}.")),
            Some(_) => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn preset(id: &str) -> &'static BoardPreset {
        BOARD_PRESETS.iter().find(|b| b.id == id).unwrap()
    }

    fn system() -> System {
        let mut s = System::new(preset("ice40hx8k")).unwrap();
        s.add("buzzer", Kind::Pwm { channels: 2, bits: 12 }).unwrap();
        s.add("fade", Kind::Custom { file: "fade.v".into(), module: "fade".into(), registers: vec![
            Register { name: "speed".into(), offset: 0, access: Access::ReadWrite },
            Register { name: "level".into(), offset: 4, access: Access::Read },
        ] }).unwrap();
        s.test = vec![TestStep::Expect("Fade speed 4".into()), TestStep::Send("+".into())];
        s
    }

    fn registers(s: &mut System) -> &mut Vec<Register> {
        match &mut s.peripherals[2].kind {
            Kind::Custom { registers, .. } => registers,
            _ => unreachable!(),
        }
    }

    #[test]
    fn saving_does_not_write_through_a_file_with_the_name_of_a_temporary_one() {
        let root = crate::engine::test_dir().unwrap();
        fs::write(root.join("mine"), "important").unwrap();
        // A hard link needs no rights on Windows. A symbolic link does the same.
        fs::hard_link(root.join("mine"), root.join(format!("{FILE}.new"))).unwrap();
        let s = system();
        s.save(&root).unwrap();
        assert_eq!(fs::read_to_string(root.join("mine")).unwrap(), "important");
        assert_eq!(System::load(&root).unwrap(), s);
        assert_eq!(fs::read_dir(&root).unwrap().count(), 3, "no temporary file is left");
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn round_trip() {
        let root = crate::engine::test_dir().unwrap();
        let project = root.join("my projekt ž");
        fs::create_dir_all(&project).unwrap();
        for id in ["ice40hx8k", "ulx3s"] {
            let mut s = system();
            (s.board, s.clock_hz) = (id.into(), System::new(preset(id)).unwrap().clock_hz);
            s.save(&project).unwrap();
            assert_eq!(System::load(&project).unwrap(), s);
            assert_eq!(fs::read_dir(&project).unwrap().count(), 1, "no temporary file is left");
        }
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn new_systems_use_the_board() {
        let hx8k = System::new(preset("ice40hx8k")).unwrap();
        assert_eq!((hx8k.clock_hz, hx8k.memory_kb), (12_000_000, 8));
        assert_eq!(hx8k.peripherals[0].board_leds.as_deref(), Some("out"));
        assert_eq!(hx8k.peripherals[0].base(), 0x1000_1000);
        let ulx3s = System::new(preset("ulx3s")).unwrap();
        assert_eq!((ulx3s.clock_hz, ulx3s.memory_kb), (25_000_000, 32));
        for s in [hx8k, ulx3s] {
            s.validate().unwrap();
        }
        let other = BOARD_PRESETS.iter().find(|b| !["ice40hx8k", "ulx3s"].contains(&b.id)).unwrap();
        assert!(System::new(other).unwrap_err().contains("supports the HX8K Breakout and the ULX3S"));
    }

    #[test]
    fn slots_never_move() {
        let mut s = System::new(preset("ice40hx8k")).unwrap();
        s.peripherals.clear();
        for (name, slot) in [("a", 1), ("b", 2), ("c", 3)] {
            assert_eq!(s.add(name, Kind::Uart).unwrap(), slot);
        }
        s.peripherals.remove(1);
        assert_eq!(s.add("d", Kind::Spi).unwrap(), 2);
        let slots = s.peripherals.iter().map(|p| (p.name.as_str(), p.slot)).collect::<Vec<_>>();
        assert_eq!(slots, [("a", 1), ("c", 3), ("d", 2)]);
        for i in 0..12 {
            s.add(&format!("x{i}"), Kind::Uart).unwrap();
        }
        assert!(s.add("last", Kind::Uart).unwrap_err().contains("All 15 slots"));
        assert_eq!(s.peripherals.len(), 15);
    }

    #[test]
    fn invalid_systems_are_rejected() {
        type Change = fn(&mut System);
        let cases: &[(&str, Change)] = &[
            ("version 2", |s| s.version = 2),
            ("Board \"icebreaker\"", |s| s.board = "icebreaker".into()),
            ("Clock 1 Hz", |s| s.clock_hz = 1),
            ("Memory 16 KB", |s| s.memory_kb = 16),
            ("leds: slot 0", |s| s.peripherals[0].slot = 0),
            ("leds: slot 16", |s| s.peripherals[0].slot = 16),
            ("leds and buzzer both use slot 1", |s| s.peripherals[1].slot = 1),
            ("named \"leds\"", |s| s.peripherals[1].name = "leds".into()),
            ("\"system\" is reserved", |s| s.peripherals[1].name = "system".into()),
            ("\"ff_x\" is reserved", |s| s.peripherals[1].name = "ff_x".into()),
            ("\"volatile\" is reserved", |s| s.peripherals[1].name = "volatile".into()),
            ("\"wire\" is reserved", |s| s.peripherals[1].name = "wire".into()),
            ("name \"Fade\"", |s| s.peripherals[1].name = "Fade".into()),
            ("name \"\"", |s| s.peripherals[1].name = String::new()),
            ("leds: a GPIO has 1 to 32 pins, not 0", |s| s.peripherals[0].kind = Kind::Gpio { width: 0 }),
            ("leds: a GPIO has 1 to 32 pins, not 33", |s| s.peripherals[0].kind = Kind::Gpio { width: 33 }),
            ("leds: the board has 8 LEDs, not 9", |s| s.peripherals[0].kind = Kind::Gpio { width: 9 }),
            ("buzzer: a PWM has 1 to 8 channels, not 9", |s| s.peripherals[1].kind = Kind::Pwm { channels: 9, bits: 8 }),
            ("buzzer: a PWM has 8 to 16 bits, not 17", |s| s.peripherals[1].kind = Kind::Pwm { channels: 1, bits: 17 }),
            ("fade.level: offset 0x2", |s| registers(s)[1].offset = 2),
            ("fade.level: offset 0x1000", |s| registers(s)[1].offset = 0x1000),
            ("speed and level both use offset 0x0", |s| registers(s)[1].offset = 0),
            ("two registers are named \"speed\"", |s| registers(s)[1].name = "speed".into()),
            ("\"base\" is reserved", |s| registers(s)[1].name = "base".into()),
            ("buzzer: PWM has no output", |s| s.peripherals[1].board_leds = Some("out".into())),
            ("leds and buzzer both drive the board's LEDs", |s| s.peripherals[1].board_leds = Some("pins".into())),
            ("C name fade_a_period", |s| {
                s.peripherals[1].name = "fade_a".into();
                registers(s)[0].name = "a_period".into();
            }),
            ("The system and clock both give a register the C name clock_hz", |s| {
                s.peripherals[2].name = "clock".into();
                registers(s)[0].name = "hz".into();
            }),
            ("\"../fade.v\" is not a .v", |s| match &mut s.peripherals[2].kind {
                Kind::Custom { file, .. } => *file = "../fade.v".into(), _ => unreachable!() }),
            ("\"1x\" is not a Verilog module", |s| match &mut s.peripherals[2].kind {
                Kind::Custom { module, .. } => *module = "1x".into(), _ => unreachable!() }),
            ("use 1 to 200 bytes", |s| s.test[0] = TestStep::Expect(String::new())),
        ];
        system().validate().unwrap();
        for (part, change) in cases {
            let mut s = system();
            change(&mut s);
            let error = s.validate().expect_err(part);
            assert!(error.contains(part), "{part:?} not in {error:?}");
        }
        let mut ulx3s = System::new(preset("ulx3s")).unwrap();
        ulx3s.memory_kb = 12;
        assert!(ulx3s.validate().unwrap_err().contains("Memory 12 KB: choose 4, 8, 16, 32, 64 KB"));

        let text = serde_json::to_string(&system()).unwrap();
        for (from, to, part) in [
            ("\"version\":1", "\"version\":1,\"colour\":3", "colour"),
            ("\"channels\":2", "\"channels\":2,\"duty\":3", "Peripheral \"buzzer\" has the unknown key \"duty\""),
            ("\"type\":\"pwm\"", "\"type\":\"dac\"", "dac"),
        ] {
            assert!(text.contains(from));
            let error = System::parse(&text.replace(from, to)).unwrap_err();
            assert!(error.contains(part), "{part:?} not in {error:?}");
        }
    }

    #[test]
    fn hash_covers_what_programs_use() {
        type Change = fn(&mut System);
        let changes: &[(&str, Change)] = &[
            ("memory", |s| s.memory_kb = 4),
            ("multiply", |s| s.cpu.mul_div = true),
            ("shifter", |s| s.cpu.fast_shift = true),
            ("clock", |s| s.clock_hz = 25_000_000),
            ("slot", |s| s.peripherals[1].slot = 9),
            ("type", |s| s.peripherals[1].kind = Kind::Spi),
            ("width", |s| s.peripherals[0].kind = Kind::Gpio { width: 7 }),
            ("bits", |s| s.peripherals[1].kind = Kind::Pwm { channels: 2, bits: 13 }),
            ("offset", |s| registers(s)[1].offset = 8),
            ("access", |s| registers(s)[1].access = Access::ReadWrite),
            ("new register", |s| registers(s).push(Register { name: "x".into(), offset: 12, access: Access::Read })),
        ];
        let hash = system().interface_hash();
        let mut seen = vec![hash];
        for (what, change) in changes {
            let mut s = system();
            change(&mut s);
            assert!(!seen.contains(&s.interface_hash()), "{what}");
            seen.push(s.interface_hash());
        }
        let same: &[(&str, Change)] = &[
            ("rename", |s| s.peripherals[2].name = "glow".into()),
            ("register rename", |s| registers(s)[0].name = "rate".into()),
            ("pin", |s| s.peripherals[0].board_leds = None),
            ("test", |s| s.test.clear()),
            ("order", |s| s.peripherals.reverse()),
            ("module", |s| match &mut s.peripherals[2].kind {
                Kind::Custom { file, module, .. } => (*file, *module) = ("x.v".into(), "x".into()), _ => unreachable!() }),
        ];
        for (what, change) in same {
            let mut s = system();
            change(&mut s);
            assert_eq!(s.interface_hash(), hash, "{what}");
        }
    }

    #[test]
    fn unreadable_file_is_kept() {
        let project = crate::engine::test_dir().unwrap();
        let newer = serde_json::to_string(&system()).unwrap().replace("\"version\":1", "\"version\":2,\"new\":0");
        for (text, part) in [("{\"version\": 1,", "line 1"), (newer.as_str(), "version 2")] {
            fs::write(project.join(FILE), text).unwrap();
            let error = System::load(&project).unwrap_err();
            assert!(error.contains(part) && error.contains(FILE), "{error}");
            assert_eq!(fs::read_to_string(project.join(FILE)).unwrap(), text);
        }
        let _ = fs::remove_dir_all(project);
    }
}
