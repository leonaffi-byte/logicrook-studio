// SPDX-License-Identifier: MPL-2.0
//! Opt-in open and vendor implementation. These images never enter the routed
//! verification cache or the programmer. The CLI and Studio run the same drivers.
use super::synthesis::Error;
use super::*;
use crate::chipdb::sha256_file;
mod includes;
mod native;
pub use native::{extend as extend_native, Flow};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Backend {
    Open(Flow),
    Quartus,
    Vivado,
    Ise,
    Ise10,
    Anlogic,
    Radiant,
    Libero,
    Efinity,
    NanoXplore,
    Ace,
    QuickLogic,
}

impl Backend {
    pub fn for_device(row: &DeviceRow) -> Option<Self> {
        if row.flow != "synth" {
            return None;
        }
        Some(match row.yfam.as_str() {
            "max10" | "cycloneive" | "cycloneiv" | "cyclone10lp" => Self::Quartus,
            "xc7" | "xcu" | "xcup" => Self::Vivado,
            "sf2" | "polarfire" => Self::Libero,
            "efinix" | "efinix_logic" => Self::Efinity,
            "achronix" => Self::Ace,
            "anlogic" => Self::Anlogic,
            "pp3" if row.device == "EOS-S3" => Self::QuickLogic,
            "medium" | "large" | "ultra"
                if matches!(
                    row.device.as_str(),
                    "NX1H35AS" | "NX1H140ATSP" | "NX2H540TSC"
                ) =>
            {
                Self::NanoXplore
            }
            "xcv" | "xcve" | "xc2vp" | "xc2v" => Self::Ise10,
            "lifcl" | "lfd2nx" if !radiant_codes(&row.device).is_empty() => Self::Radiant,
            key if key.starts_with("xc") && ise_models().contains(row.device.as_str()) => Self::Ise,
            _ => return None,
        })
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::Open(f) => f.name(),
            Self::Quartus => "Quartus",
            Self::Vivado => "Vivado",
            Self::Ise => "ISE 14.7",
            Self::Ise10 => "ISE 10.1",
            Self::Ace => "Achronix ACE",
            Self::Anlogic => "Tang Dynasty",
            Self::Radiant => "Radiant",
            Self::Libero => "Libero SoC",
            Self::Efinity => "Efinity",
            Self::NanoXplore => "NanoXplore",
            Self::QuickLogic => "QuickLogic F4PGA",
        }
    }

    pub fn constraints(self) -> &'static str {
        match self {
            Self::Open(f) => match f {
                Flow::Certus => "pdc",
                Flow::Virtex7 => "xdc",
                Flow::Spartan => "ucf",
                Flow::CoolRunner
                | Flow::GreenPak
                | Flow::Pal
                | Flow::Xpla
                | Flow::Gal
                | Flow::Pld
                | Flow::Lc4k
                | Flow::Atf15
                | Flow::Atf1508
                | Flow::Ice65
                | Flow::Xc4k
                | Flow::Virtex
                | Flow::Virtex4
                | Flow::Virtex5
                | Flow::Virtex6
                | Flow::VirtexV7
                | Flow::Spartan6
                | Flow::Spartan3
                | Flow::Virtex2
                | Flow::Spld => "pcf",
                Flow::Max | Flow::Cyclone10 | Flow::Cyclone4 => "tsv",
                Flow::MaxV => "pins",
            },
            Self::Quartus => "qsf",
            Self::Vivado => "xdc",
            Self::Ise | Self::Ise10 => "ucf",
            Self::Anlogic => "adc",
            Self::Ace | Self::Radiant | Self::Libero => "pdc",
            Self::Efinity => "xml",
            Self::NanoXplore => "json",
            Self::QuickLogic => "pcf",
        }
    }

    fn image(self, top: &str) -> String {
        match self {
            Self::QuickLogic => return format!("{top}.bit"),
            Self::Ace => "design.jam",
            Self::Open(f) => match f {
                Flow::CoolRunner
                | Flow::Pal
                | Flow::Xpla
                | Flow::Gal
                | Flow::Pld
                | Flow::Lc4k
                | Flow::Atf15
                | Flow::Atf1508
                | Flow::Spld => "design.jed",
                Flow::GreenPak => "design.txt",
                Flow::Max | Flow::MaxV => "design.pof",
                Flow::Cyclone10 | Flow::Cyclone4 => "design.rbf",
                Flow::Ice65 | Flow::Xc4k => "design.bin",
                _ => "design.bit",
            },
            Self::Quartus => "logic.sof",
            Self::Libero => "design.dat",
            Self::Efinity => "design.hex",
            Self::NanoXplore => "design.nxb",
            Self::Vivado | Self::Ise | Self::Ise10 | Self::Radiant | Self::Anlogic => "design.bit",
        }
        .to_string()
    }

    pub fn evidence(self) -> &'static str {
        match self {
            Self::Open(f) => f.evidence(),
            Self::Quartus => "results/quartus/README.md",
            Self::Vivado => "results/vivado/README.md",
            Self::Ise => "results/ise/README.md",
            Self::Ise10 => "results/ise10/README.md",
            Self::Ace => "results/ace/README.md",
            Self::Anlogic => "results/anlogic/README.md",
            Self::Radiant => "results/radiant/README.md",
            Self::Libero => "results/libero/README.md",
            Self::Efinity => "results/efinity/README.md",
            Self::NanoXplore => "results/nanoxplore/README.md",
            Self::QuickLogic => "results/quicklogic/README.md",
        }
    }

    pub fn scope(self) -> &'static str {
        match self {
            Self::Open(f) => f.scope(),
            Self::Quartus => {
                "Quartus required. Software builds cover a sample of order codes for each model."
            }
            Self::QuickLogic => {
                "EOS-S3 only. Requires the pinned Linux tools or WSL. Check I/O mux and firmware."
            }
            _ => "Experimental driver. Tested with fixtures only.",
        }
    }

    // Write only the embedded, reviewed driver and its data into a fresh
    // private directory. Never load Python code from a project or checkout.
    fn stage(self, root: &Path) -> std::io::Result<PathBuf> {
        let scripts = root.join("scripts");
        let lib = root.join("lib");
        fs::create_dir(&scripts)?;
        fs::create_dir(&lib)?;
        if matches!(self, Self::Libero | Self::Efinity | Self::Anlogic) {
            fs::write(
                lib.join("synth_other.tsv"),
                include_bytes!("../../../lib/synth_other.tsv"),
            )?;
        }
        let (name, code) = match self {
            Self::Open(f) => f.stage(&lib, &scripts)?,
            Self::QuickLogic => {
                fs::write(
                    lib.join("quicklogic_lock.tsv"),
                    include_bytes!("../../../lib/quicklogic_lock.tsv"),
                )?;
                fs::write(
                    scripts.join("open_tristate.py"),
                    include_bytes!("../../../scripts/open_tristate.py"),
                )?;
                (
                    "quicklogic_build.py",
                    include_str!("../../../scripts/quicklogic_build.py"),
                )
            }
            Self::Ace => (
                "build_ace.py",
                include_str!("../../../scripts/build_ace.py"),
            ),
            Self::NanoXplore => (
                "build_nanoxplore.py",
                include_str!("../../../scripts/build_nanoxplore.py"),
            ),
            Self::Anlogic => (
                "build_anlogic.py",
                include_str!("../../../scripts/build_anlogic.py"),
            ),
            Self::Libero => (
                "build_libero.py",
                include_str!("../../../scripts/build_libero.py"),
            ),
            Self::Efinity => (
                "build_efinity.py",
                include_str!("../../../scripts/build_efinity.py"),
            ),
            Self::Quartus => {
                fs::write(
                    lib.join("synth_intel.tsv"),
                    include_bytes!("../../../lib/synth_intel.tsv"),
                )?;
                fs::write(
                    scripts.join("synth_intel_catalog.py"),
                    include_bytes!("../../../scripts/synth_intel_catalog.py"),
                )?;
                (
                    "build_quartus.py",
                    include_str!("../../../scripts/build_quartus.py"),
                )
            }
            Self::Vivado => {
                fs::write(
                    lib.join("synth_xilinx.tsv"),
                    include_bytes!("../../../lib/synth_xilinx.tsv"),
                )?;
                (
                    "build_vivado.py",
                    include_str!("../../../scripts/build_vivado.py"),
                )
            }
            Self::Ise | Self::Ise10 => {
                fs::write(
                    lib.join("synth_xilinx.tsv"),
                    include_bytes!("../../../lib/synth_xilinx.tsv"),
                )?;
                fs::write(
                    lib.join("ise_devices.tsv"),
                    include_bytes!("../../../lib/ise_devices.tsv"),
                )?;
                if self == Self::Ise10 {
                    fs::write(
                        lib.join("ise10_devices.tsv"),
                        include_bytes!("../../../lib/ise10_devices.tsv"),
                    )?;
                    fs::write(
                        scripts.join("build_ise.py"),
                        include_bytes!("../../../scripts/build_ise.py"),
                    )?;
                    (
                        "build_ise10.py",
                        include_str!("../../../scripts/build_ise10.py"),
                    )
                } else {
                    (
                        "build_ise.py",
                        include_str!("../../../scripts/build_ise.py"),
                    )
                }
            }
            Self::Radiant => {
                fs::write(
                    lib.join("radiant_parts.tsv"),
                    include_bytes!("../../../lib/radiant_parts.tsv"),
                )?;
                (
                    "build_radiant.py",
                    include_str!("../../../scripts/build_radiant.py"),
                )
            }
        };
        let path = scripts.join(name);
        fs::write(&path, code)?;
        Ok(path)
    }
}

fn ise_models() -> &'static HashSet<&'static str> {
    static MODELS: std::sync::OnceLock<HashSet<&str>> = std::sync::OnceLock::new();
    MODELS.get_or_init(|| {
        include_str!("../../../lib/ise_devices.tsv")
            .lines()
            .skip(1)
            .filter_map(|s| s.split('\t').nth(1))
            .collect()
    })
}

pub(super) fn radiant_codes(device: &str) -> &'static str {
    include_str!("../../../lib/radiant_parts.tsv")
        .lines()
        .skip(1)
        .find_map(|s| {
            let mut columns = s.split('\t');
            if columns.next()? != device {
                return None;
            }
            columns.nth(1)
        })
        .unwrap_or("")
}

// Only these package names are supported by the pinned EOS-S3 database.
// EOSS3 and EOS_S3 remain base model aliases, never package selections.
pub const EOS_PARTS: &[&str] = &[
    "EOS-S3-PD64",
    "EOS-S3-PU64",
    "EOS-S3-WR42",
    "EOS3FF512-PDN64",
    "EOS3FLF512-PDN64",
    "EOS3CF512-PDN64",
    "EOS3CLF512-PDN64",
    "EOS3FF512-WRN42",
    "EOS3FLF512-WRN42",
    "EOS3CF512-WRN42",
    "EOS3CLF512-WRN42",
];

pub const STANDARDS: &[&str] = &[
    "3.3-V LVTTL",
    "3.3-V LVCMOS",
    "2.5 V",
    "1.8 V",
    "1.5 V",
    "1.2 V",
];

fn override_path(key: &str) -> Option<PathBuf> {
    std::env::var_os(key)
        .filter(|p| !p.is_empty())
        .map(PathBuf::from)
}

pub fn python() -> Option<PathBuf> {
    override_path("FPGAFLOW_PYTHON").or_else(|| {
        let names = if cfg!(windows) {
            ["python", "python3"]
        } else {
            ["python3", "python"]
        };
        names.iter().find_map(|name| find_in_system_path(name))
    })
}

pub fn quartus() -> Option<PathBuf> {
    if let Some(p) = override_path("QUARTUS_SH") {
        return Some(p);
    }
    if let Some(root) = override_path("QUARTUS_ROOTDIR") {
        return ["bin64", "bin"]
            .iter()
            .find_map(|d| find_exe(&root.join(d), &["quartus_sh"]));
    }
    if let Some(path) = find_in_system_path("quartus_sh") {
        return Some(path);
    }
    #[cfg(windows)]
    for base in [r"C:\intelFPGA_lite", r"C:\intelFPGA"] {
        let mut versions: Vec<_> = fs::read_dir(base)
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .collect();
        versions.sort();
        for dir in versions.iter().rev() {
            if let Some(bin) = find_exe(&dir.join("quartus/bin64"), &["quartus_sh"]) {
                return Some(bin);
            }
        }
    }
    None
}

#[derive(Clone, Default, PartialEq)]
pub struct SpartanOptions {
    pub opt_goal: String,
    pub effort: String,
    pub startup_clk: String,
    pub seed: Option<u32>,
    pub prom_bin: bool,
}

impl SpartanOptions {
    fn validate(&self, driver: Backend) -> Result<(), Error> {
        if driver != Backend::Open(Flow::Spartan) && *self != Self::default() {
            return Err("Only native Spartan builds support --opt-goal, --effort, --startup-clk, --seed and --prom-bin.".to_string().into());
        }
        if !matches!(self.opt_goal.as_str(), "" | "speed" | "area" | "fast") {
            return Err("Choose speed, area or fast for --opt-goal."
                .to_string()
                .into());
        }
        if !matches!(self.effort.as_str(), "" | "normal" | "high") {
            return Err("Choose normal or high for --effort.".to_string().into());
        }
        if !matches!(
            self.startup_clk.as_str(),
            "" | "Cclk" | "JtagClk" | "UserClk"
        ) {
            return Err("Choose Cclk, JtagClk or UserClk for --startup-clk."
                .to_string()
                .into());
        }
        if self.seed == Some(0) {
            return Err("--seed must be positive.".to_string().into());
        }
        Ok(())
    }

    fn clock(&self) -> &str {
        if self.startup_clk.is_empty() {
            "Cclk"
        } else {
            &self.startup_clk
        }
    }

    fn effort(&self) -> &str {
        if self.effort.is_empty() {
            "normal"
        } else {
            &self.effort
        }
    }

    fn goal(&self) -> &str {
        if self.opt_goal.is_empty() {
            "speed"
        } else {
            &self.opt_goal
        }
    }

    fn configure(&self, cmd: &mut Command, settings: &mut BTreeMap<String, String>) {
        let seed = self.seed.unwrap_or(1).to_string();
        for (flag, key, value) in [
            ("--opt-goal", "opt_goal", self.goal()),
            ("--effort", "effort", self.effort()),
            ("--startup-clk", "startup_clk", self.clock()),
            ("--seed", "seed", seed.as_str()),
        ] {
            cmd.arg(flag).arg(value);
            settings.insert(key.into(), value.into());
        }
        if self.prom_bin {
            cmd.arg("--prom-bin");
            settings.insert("prom_bin".into(), "design.bin".into());
        }
    }
}

#[derive(Clone, Default, PartialEq)]
pub struct Request {
    pub native: bool,
    pub seeds: Option<u8>,
    pub spartan: SpartanOptions,
    pub extras: Vec<PathBuf>,
    pub device: String,
    pub part: String,
    pub top: String,
    pub sources: Vec<PathBuf>,
    pub constraints: PathBuf,
    pub sdc: PathBuf,
    pub project_file: PathBuf,
    pub package: String,
    pub speed: String,
    pub range: String,
    pub voltage: String,
    pub clock: String,
    pub no_clock: bool,
    pub mhz: String,
    pub io_standard: String,
    pub tool: Option<PathBuf>,
}

fn extension(path: &Path) -> String {
    path.extension()
        .unwrap_or_default()
        .to_string_lossy()
        .to_ascii_lowercase()
}

fn hdl(path: &Path) -> bool {
    matches!(extension(path).as_str(), "v" | "sv" | "vhd" | "vhdl")
}

impl Request {
    /// Keep HDL order, including VHDL package declarations. External tools
    /// and electrical settings are never taken from an untrusted project.
    pub fn project(&mut self, dir: &Path) -> Result<(), Error> {
        let cfg = crate::core::parse_cfg(&dir.join("design.cfg"));
        for (key, value) in [
            ("DEVICE", &mut self.device),
            ("TOP", &mut self.top),
            ("CLK", &mut self.clock),
            ("FREQ", &mut self.mhz),
        ] {
            if value.is_empty() {
                *value = cfg.get(key).cloned().unwrap_or_default();
            }
        }
        let listed = cfg.get("SRCS").map(String::as_str).unwrap_or_default();
        if listed.trim().is_empty() {
            for entry in fs::read_dir(dir)? {
                let path = entry?.path();
                if path.is_file() && hdl(&path) && !is_tb_name(&path.to_string_lossy()) {
                    self.sources.push(path);
                }
            }
            self.sources.sort();
        } else {
            for name in listed.split_whitespace() {
                let rel = safe_rel_path(name)
                    .ok_or_else(|| format!("Invalid HDL path '{name}' in SRCS"))?;
                self.sources.push(dir.join(rel));
            }
        }
        Ok(())
    }

    fn target<'a>(&self, rows: &'a [DeviceRow]) -> Result<(&'a DeviceRow, Backend, String), Error> {
        let (row, suffix) = resolve_device(rows, &self.device)?;
        if self.native {
            let driver = Backend::native_for_device(row).filter(|_| suffix.is_empty())
                .ok_or_else(|| format!("No additional vendor-free route for {}. See 'fpgaflow devices --status native'.", self.device))?;
            let given = self.device.trim().to_ascii_uppercase();
            let part = if self.part.trim().is_empty() {
                given.clone()
            } else {
                self.part.trim().to_ascii_uppercase()
            };
            if !Backend::native_codes(row).contains(&part)
                || (!given.eq_ignore_ascii_case(&row.device)
                    && given != part
                    && driver != Backend::QuickLogic)
                || (driver == Backend::QuickLogic
                    && EOS_PARTS.contains(&given.as_str())
                    && given != part)
            {
                return Err(format!(
                    "Select a matching exact part with --part. Run 'fpgaflow devices --device {}'.",
                    row.device
                )
                .into());
            }
            return Ok((row, driver, part));
        }
        let driver = Backend::for_device(row)
            .filter(|_| suffix.is_empty())
            .ok_or_else(|| {
                format!(
                    "{} has no external bitstream driver. See 'fpgaflow devices --device {}'.",
                    self.device, self.device
                )
            })?;
        let mut part = self.part.trim().to_owned();
        if driver == Backend::QuickLogic {
            part.make_ascii_uppercase();
            let given = self.device.to_ascii_uppercase();
            if part.is_empty() {
                part = given.clone();
            }
            if !EOS_PARTS.contains(&part.as_str())
                || (EOS_PARTS.contains(&given.as_str()) && part != given)
            {
                return Err(
                    "Select an exact EOS-S3 package with --part, e.g. EOS-S3-PU64."
                        .to_string()
                        .into(),
                );
            }
        }
        if driver == Backend::Ace
            && !part
                .to_ascii_uppercase()
                .starts_with(&format!("AC22I{}-", row.device))
        {
            return Err(
                format!("Supply the complete AC22i{} part with --part.", row.device).into(),
            );
        }
        if driver == Backend::NanoXplore {
            if !row.device.eq_ignore_ascii_case(&self.device)
                || (!part.is_empty() && !row.device.eq_ignore_ascii_case(&part))
            {
                return Err(format!("Specify the exact NanoXplore device {}.", row.device).into());
            }
            part = row.device.clone();
        }
        if driver == Backend::Libero {
            if part.is_empty() {
                part = self.device.clone();
            }
            part.make_ascii_uppercase();
            if (part != row.device && !row.aliases.contains(&part))
                || (!self.device.eq_ignore_ascii_case(&row.device)
                    && !self.device.eq_ignore_ascii_case(&part))
            {
                return Err(format!("Select one listed Libero die for {}.", row.device).into());
            }
        }
        if driver == Backend::Efinity
            && !part
                .strip_prefix(&row.device)
                .is_some_and(|tail| tail.starts_with(|c: char| c.is_ascii_alphabetic()))
        {
            return Err(format!(
                "Supply the packaged Efinity device for {}, e.g. Ti60F225 for Ti60.",
                row.device
            )
            .into());
        }
        let listed = matches!(
            driver,
            Backend::Quartus | Backend::Radiant | Backend::Anlogic
        );
        if listed
            && part.is_empty()
            && row
                .aliases
                .iter()
                .any(|a| a.eq_ignore_ascii_case(&self.device))
        {
            part = self.device.clone();
        }
        if part.is_empty()
            || !part
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
            || !part.as_bytes()[0].is_ascii_alphanumeric()
        {
            return Err(format!(
                "Supply --part with the exact order code for {}.",
                row.device
            )
            .into());
        }
        if listed {
            part.make_ascii_uppercase();
            if !row.aliases.contains(&part)
                || (!self.device.eq_ignore_ascii_case(&row.device)
                    && !self.device.eq_ignore_ascii_case(&part))
            {
                return Err(format!(
                    "Use one exact {} part listed for {}.",
                    driver.name(),
                    row.device
                )
                .into());
            }
        }
        if matches!(driver, Backend::Vivado | Backend::Ise | Backend::Ise10) {
            let upper = part.to_ascii_uppercase();
            let model = rows
                .iter()
                .filter(|d| {
                    d.flow == "synth" && d.yfam.starts_with("xc") && upper.starts_with(&d.device)
                })
                .max_by_key(|d| d.device.len());
            if model.is_none_or(|d| d.device != row.device) {
                return Err(
                    format!("The {} part must match {}.", driver.name(), row.device).into(),
                );
            }
        }
        Ok((row, driver, part))
    }
}

#[derive(Debug, serde::Serialize)]
pub struct Report {
    #[serde(skip)]
    pub dir: PathBuf,
    pub device: String,
    pub part: String,
    pub backend: &'static str,
    pub top: String,
    pub image: String,
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub settings: BTreeMap<String, String>,
    pub bytes: u64,
    pub sha256: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub prom_sha256: Option<String>,
    pub elapsed_s: f64,
    pub verdict: &'static str,
    pub limits: &'static str,
    pub notices: Vec<String>,
}

/// Surface critical fitter warnings and slack where the user makes the
/// export decision. Keep the complete log and reports for investigation.
fn quartus_notices(out: &Path) -> std::io::Result<Vec<String>> {
    let mut notes = Vec::new();
    for line in BufReader::new(fs::File::open(out.join("quartus.log"))?).split(b'\n') {
        let bytes = line?;
        let text = String::from_utf8_lossy(&bytes);
        let line = text.trim();
        if line.starts_with("Critical Warning") && !notes.iter().any(|n| n == line) {
            notes.push(line.to_owned());
        }
    }
    for line in BufReader::new(fs::File::open(out.join("logic.sta.rpt"))?).split(b'\n') {
        let bytes = line?;
        let text = String::from_utf8_lossy(&bytes);
        let mut fields = text.split(';').skip(1).map(str::trim);
        if fields.next() == Some("Worst-case Slack") {
            if let (Some(setup), Some(hold)) = (fields.next(), fields.next()) {
                notes.push(format!(
                    "TimeQuest worst-case slack in ns — setup {setup}, hold {hold}."
                ));
            }
            break;
        }
    }
    Ok(notes)
}

fn quicklogic_notices(
    out: &Path,
    req: &Request,
    part: &str,
    image: &str,
    digest: &str,
) -> Result<Vec<String>, Error> {
    let result: serde_json::Value = serde_json::from_slice(&fs::read(out.join("result.json"))?)
        .map_err(|err| Error(EXIT_BUILD_FAILED, format!("Invalid EOS-S3 report: {err}")))?;
    let count = result["fasm_features_read_back"].as_u64().unwrap_or(0);
    if result["exported"] != true
        || result["part"] != part
        || result["top"] != req.top
        || result["sha256"][image] != digest
        || count == 0
        || !result["undecoded_blocks"]
            .as_object()
            .is_some_and(|b| b.is_empty())
        || (!req.no_clock && result["timing_met"] != true)
    {
        return Err(Error(
            EXIT_BUILD_FAILED,
            "EOS-S3 readback or timing report does not match the requested build.".into(),
        ));
    }
    let mut notes = vec![format!("Read back {count} routed FASM features. Check the I/O mux settings and SoC firmware before use.")];
    for (key, label) in [("PB-RAM", "RAM"), ("PB-MULT", "multiplier")] {
        if let Some(n) = result["blocks"][key].as_u64().filter(|&n| n > 0) {
            let suffix = if n == 1 { "" } else { "s" };
            notes.push(format!("Decoded {n} {label} block{suffix} from the image."));
        }
    }
    if let Some(mhz) = result["estimated_fmax_mhz"].as_f64() {
        notes.push(format!(
            "Estimated maximum frequency {mhz:.2} MHz. Review the setup and hold reports."
        ));
    } else {
        notes.push("No clock specified. No clock timing result.".into());
    }
    // The fabric image has no RAM contents. Firmware has to write them.
    if let Some(name) = result["ram_init_file"].as_str() {
        let words = result["ram_init_words"].as_u64().unwrap_or(0);
        if name != format!("{}_ram.mem", req.top)
            || words == 0
            || result["sha256"][name].as_str() != Some(sha256_file(&out.join(name))?.as_str())
        {
            return Err(Error(
                EXIT_BUILD_FAILED,
                "The EOS-S3 RAM contents file does not match the build report.".into(),
            ));
        }
        notes.push(format!(
            "The image does not include the block RAM contents. After configuration, Cortex-M4 firmware must load the {words} words in {name} to 0x40018000-0x4001BFFF."
        ));
    }
    Ok(notes)
}

pub fn check_output(out: &Path) -> std::io::Result<()> {
    if out.exists() && fs::read_dir(out)?.next().is_some() {
        return Err(std::io::Error::other(
            "choose a new or empty output directory",
        ));
    }
    Ok(())
}

// The PROM file must be the entire field-e payload of the checked .bit file.
fn checked_prom_digest(out: &Path) -> Result<String, Error> {
    let file = out.join("design.bin");
    let invalid = || {
        Error(
            EXIT_BUILD_FAILED,
            "Spartan PROM payload differs from design.bit".into(),
        )
    };
    let bit = fs::read(out.join("design.bit"))?;
    let meta = fs::symlink_metadata(&file)?;
    if !meta.is_file() || meta.len() == 0 || meta.len() + 5 > bit.len() as u64 {
        return Err(invalid());
    }
    let raw = fs::read(file)?;
    let start = bit
        .len()
        .checked_sub(raw.len())
        .filter(|&n| n >= 5)
        .ok_or_else(invalid)?;
    if bit[start - 5] != b'e'
        || bit[start - 4..start] != (raw.len() as u32).to_be_bytes()
        || bit[start..] != raw
    {
        return Err(invalid());
    }
    Ok(crate::chipdb::sha256_hex(&raw))
}

impl Report {
    pub fn export(&self, out: &Path) -> std::io::Result<()> {
        check_output(out)?;
        fs::create_dir_all(out)?;
        // Publish the image last, after the reports. Never truncate existing files.
        let image = self.dir.join(&self.image);
        if sha256_file(&image)? != self.sha256 {
            return Err(std::io::Error::other(
                "The bitstream changed after the build",
            ));
        }
        let prom = self.dir.join("design.bin");
        if let Some(hash) = &self.prom_sha256 {
            if !fs::symlink_metadata(&prom)?.is_file() || sha256_file(&prom)? != *hash {
                return Err(std::io::Error::other(
                    "The PROM image changed after the build",
                ));
            }
        }
        let mut files = Vec::new();
        for entry in fs::read_dir(&self.dir)? {
            let entry = entry?;
            if entry.file_type()?.is_file()
                && entry.path() != image
                && !(self.prom_sha256.is_some() && entry.path() == prom)
            {
                files.push((entry.path(), None));
            }
        }
        if let Some(hash) = &self.prom_sha256 {
            files.push((prom, Some(hash)));
        }
        files.push((image, Some(&self.sha256)));
        for (src, expected) in files {
            let mut input = fs::File::open(&src)?;
            let dest = out.join(src.file_name().unwrap());
            let mut output = fs::File::create_new(&dest)?;
            let published = (|| -> std::io::Result<()> {
                std::io::copy(&mut input, &mut output)?;
                output.sync_all()?;
                if let Some(hash) = expected {
                    if sha256_file(&dest)? != *hash {
                        return Err(std::io::Error::other(
                            "The exported image does not match the build",
                        ));
                    }
                }
                Ok(())
            })();
            if let Err(e) = published {
                drop(output);
                let _ = fs::remove_file(dest);
                return Err(e);
            }
        }
        Ok(())
    }
}

/// Pass an optional clock target to drivers that estimate timing. The driver
/// refuses to write an image that misses it.
fn clock_target(
    driver: Backend,
    req: &Request,
    cmd: &mut Command,
    settings: &mut BTreeMap<String, String>,
) -> Result<(), Error> {
    let mhz = req.mhz.trim();
    let flag = match driver {
        Backend::Open(flow) if !mhz.is_empty() => flow.clock_flag(),
        _ => None,
    };
    let Some(flag) = flag else {
        return Ok(());
    };
    if !mhz.parse::<f64>().is_ok_and(|v| v.is_finite() && v > 0.0) {
        return Err("The clock target must be a positive frequency in MHz."
            .to_string()
            .into());
    }
    cmd.args([flag, mhz]);
    settings.insert("mhz".into(), mhz.into());
    Ok(())
}

// Stage only HDL and PCF inputs so WSL and Linux can use the same relative
// paths without translating host filenames or interpolating a shell command.
fn linux_command(
    driver: Backend,
    req: &Request,
    part: &str,
    root: &Path,
    settings: &mut BTreeMap<String, String>,
) -> Result<Command, Error> {
    let prefix = req.tool.clone().or_else(|| {
        override_path(match driver {
            Backend::QuickLogic => "FPGAFLOW_QUICKLOGIC",
            Backend::Open(Flow::Atf1508) => "FPGAFLOW_ATF1508",
            Backend::Open(Flow::Max | Flow::Cyclone10) => "FPGAFLOW_OPEN_INTEL",
            _ => "FPGAFLOW_OPENFPGA",
        })
    });
    if prefix
        .as_ref()
        .is_some_and(|p| !p.to_string_lossy().starts_with('/'))
    {
        return Err("The tools folder must be an absolute Linux path."
            .to_string()
            .into());
    }
    #[cfg(windows)]
    let mut cmd = {
        let distro = std::env::var("FPGAFLOW_WSL_DISTRO").unwrap_or_else(|_| "Ubuntu-24.04".into());
        let mut cmd = Command::new("wsl.exe");
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd.arg("--distribution")
            .arg(&distro)
            .arg("--cd")
            .arg(root)
            .args(["--exec", "/usr/bin/python3"]);
        settings.insert("wsl_distribution".into(), distro);
        cmd
    };
    #[cfg(not(windows))]
    let mut cmd = Command::new(python().ok_or_else(|| "Install Python 3.".to_string())?);
    let script = driver.stage(root)?;
    let quick = driver == Backend::QuickLogic;
    let pins = format!("pins.{}", driver.constraints());
    cmd.current_dir(root)
        .args(["-I", "-B"])
        .arg(format!(
            "scripts/{}",
            script.file_name().unwrap().to_string_lossy()
        ))
        .args([
            if quick { "--part" } else { "--device" },
            part,
            "--top",
            &req.top,
            "--out",
            "output",
            if driver.constraints() == "tsv" {
                "--pins"
            } else {
                "--pcf"
            },
            &pins,
        ]);
    if let Some(prefix) = prefix {
        cmd.arg("--toolchain").arg(prefix);
    } else if quick {
        cmd.args(["--toolchain", "~/.local/share/logicrook/quicklogic"]);
    }
    if quick && req.no_clock {
        cmd.arg("--no-clock");
        settings.insert("no_clock".into(), "true".into());
    } else if quick {
        if !valid_identifier(&req.clock)
            || !req
                .mhz
                .parse::<f64>()
                .is_ok_and(|v| v.is_finite() && v > 0.0)
        {
            return Err(
                "EOS-S3 requires --clock NAME --freq MHz or explicit --no-clock."
                    .to_string()
                    .into(),
            );
        }
        cmd.arg("--clock").arg(format!("{}={}", req.clock, req.mhz));
        settings.insert("clock".into(), req.clock.clone());
        settings.insert("mhz".into(), req.mhz.clone());
    }
    clock_target(driver, req, &mut cmd, settings)?;
    if let Some(n) = req.seeds.filter(|_| quick) {
        cmd.arg("--seeds").arg(n.to_string());
        settings.insert("seeds".into(), n.to_string());
    }
    fs::copy(&req.constraints, root.join(&pins))?;
    if quick && !req.extras.is_empty() {
        let dir = root.join("extras");
        fs::create_dir(&dir)?;
        let mut seen = HashSet::new();
        for path in &req.extras {
            let name = path
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or_default();
            if !path.is_file()
                || !matches!(
                    extension(path).as_str(),
                    "vh" | "svh" | "hex" | "mem" | "bin" | "dat"
                )
                || !name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
                || !seen.insert(name.to_ascii_lowercase())
            {
                return Err(
                    format!("Invalid or duplicate EOS-S3 include or memory file: {name}").into(),
                );
            }
            fs::copy(path, dir.join(name))?;
            cmd.arg("--extra").arg(format!("extras/{name}"));
        }
        settings.insert("extra_files".into(), req.extras.len().to_string());
    }
    for (index, path) in req.sources.iter().enumerate() {
        let ext = extension(path);
        if !matches!(ext.as_str(), "v" | "sv") {
            return Err("This route requires Verilog or SystemVerilog inputs."
                .to_string()
                .into());
        }
        let name = format!("source{index}.{ext}");
        fs::copy(path, root.join(&name))?;
        if !quick {
            cmd.arg("--source");
        }
        cmd.arg(name);
    }
    Ok(cmd)
}

fn command(
    req: &Request,
    driver: Backend,
    part: &str,
    root: &Path,
    settings: &mut BTreeMap<String, String>,
) -> Result<Command, Error> {
    if driver.linux() {
        return linux_command(driver, req, part, root, settings);
    }
    let ext = driver.constraints();
    let project_input = driver == Backend::Efinity;
    let python = python().ok_or_else(|| "Install Python 3 or set FPGAFLOW_PYTHON".to_string())?;
    let mut cmd = Command::new(python);
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    // Isolated mode excludes user site directories, PYTHONPATH and the current directory.
    cmd.args(["-I", "-B", "-c", "import runpy,sys,os; sys.argv.pop(0); sys.path.insert(0,os.path.dirname(sys.argv[0])); runpy.run_path(sys.argv[0],run_name='__main__')"]);
    cmd.current_dir(root).arg(driver.stage(root)?);
    if let Some(n) = req.seeds {
        cmd.arg("--seeds").arg(n.to_string());
        settings.insert("seeds".into(), n.to_string());
    }
    if driver == Backend::Open(Flow::Spartan) {
        req.spartan.configure(&mut cmd, settings);
    }
    clock_target(driver, req, &mut cmd, settings)?;
    cmd.args(["--device", part])
        .arg("--out")
        .arg(root.join("output"));
    if !project_input {
        cmd.args(["--top", &req.top]);
    }
    let copies = if matches!(driver, Backend::Open(_)) {
        includes::resolve(&req.sources, &root.join("sources"))?
    } else {
        req.sources.clone()
    };
    for source in &copies {
        cmd.arg("--source").arg(std::path::absolute(source)?);
    }
    cmd.arg(
        if matches!(driver, Backend::Open(Flow::Cyclone4 | Flow::MaxV)) {
            "--pins".to_string()
        } else if driver == Backend::NanoXplore {
            "--constraints".to_string()
        } else if project_input {
            "--project".to_string()
        } else {
            format!("--{ext}")
        },
    )
    .arg(std::path::absolute(&req.constraints)?);
    if matches!(driver, Backend::Anlogic | Backend::Libero | Backend::Ace) {
        if !req.sdc.is_file() || extension(&req.sdc) != "sdc" {
            return Err(format!(
                "{} requires --sdc and a timing constraint file.",
                driver.name()
            )
            .into());
        }
        cmd.arg("--sdc").arg(std::path::absolute(&req.sdc)?);
    }
    if driver == Backend::Anlogic {
        if !req.project_file.as_os_str().is_empty() {
            cmd.arg("--project")
                .arg(std::path::absolute(&req.project_file)?);
        }
    }
    if matches!(
        driver,
        Backend::Anlogic | Backend::NanoXplore | Backend::Ace
    ) {
        if let Some(synth) = crate::core::locate_repo_root()
            .and_then(|root| NativeToolchain::detect(&root))
            .and_then(|tc| tc.synth)
        {
            cmd.arg("--yosys").arg(synth);
        }
    }
    if driver == Backend::Libero {
        for (name, val) in [
            ("voltage", &req.voltage),
            ("speed", &req.speed),
            ("package", &req.package),
            ("range", &req.range),
        ] {
            if val.is_empty() {
                return Err(format!("Libero requires --{name}.").into());
            }
            cmd.arg(format!("--{name}={val}"));
            settings.insert(name.to_string(), val.clone());
        }
    }
    match driver {
        Backend::Open(flow) => flow.configure(&mut cmd, req)?,
        Backend::Quartus => {
            if !valid_identifier(&req.clock)
                || req.clock.contains('$')
                || !req.mhz.parse::<f64>().is_ok_and(|m| m > 0.0 && m <= 1000.0)
                || !STANDARDS.contains(&req.io_standard.as_str())
            {
                return Err("Quartus requires --clock PORT, --freq MHz and an explicit --io-standard. See 'fpgaflow help bitstream'.".to_string().into());
            }
            let path = req.tool.clone().or_else(quartus).ok_or_else(|| {
                "Install Quartus Prime and set QUARTUS_SH or --tool to quartus_sh.".to_string()
            })?;
            settings.insert("clock".into(), req.clock.clone());
            settings.insert("mhz".into(), req.mhz.clone());
            settings.insert("io_standard".into(), req.io_standard.clone());
            cmd.arg("--quartus-sh")
                .arg(std::path::absolute(path)?)
                .args([
                    "--clock",
                    &req.clock,
                    "--mhz",
                    &req.mhz,
                    "--io-standard",
                    &req.io_standard,
                ]);
        }
        other => {
            if let Some(path) = &req.tool {
                let flag = match other {
                    Backend::Vivado => "--vivado",
                    Backend::Ise | Backend::Ise10 => "--ise-bin",
                    Backend::Ace => "--ace",
                    Backend::Anlogic => "--td",
                    Backend::NanoXplore => "--nxpython",
                    Backend::Radiant => "--radiant",
                    Backend::Libero => "--libero",
                    Backend::Efinity => "--efx-run",
                    Backend::Quartus | Backend::QuickLogic | Backend::Open(_) => unreachable!(),
                };
                cmd.arg(flag).arg(std::path::absolute(path)?);
            }
        }
    }
    Ok(cmd)
}

pub fn run(req: &Request, rows: &[DeviceRow], cancel: &AtomicBool) -> Result<Report, Error> {
    if cancel.load(Ordering::Relaxed) {
        return Err(Error(EXIT_CANCELLED, "Bitstream build cancelled".into()));
    }
    let start = Instant::now();
    let (row, driver, part) = req.target(rows)?;
    if !req.extras.is_empty() && driver != Backend::QuickLogic {
        return Err("--extra is supported on EOS-S3 only.".to_string().into());
    }
    if let Some(n) = req.seeds {
        if !(1..=8).contains(&n)
            || !matches!(
                driver,
                Backend::Open(Flow::Certus | Flow::Spartan) | Backend::QuickLogic
            )
        {
            return Err(
                "Specify 1 to 8 seeds on Certus-NX, Spartan or EOS-S3 only."
                    .to_string()
                    .into(),
            );
        }
    }
    req.spartan.validate(driver)?;
    let project_input = driver == Backend::Efinity;
    if project_input && (!req.sources.is_empty() || !req.top.is_empty()) {
        return Err(
            "Efinity requires a trusted XML project that defines its sources and top."
                .to_string()
                .into(),
        );
    }
    if !project_input && (!valid_identifier(&req.top) || req.top.contains('$')) {
        return Err("Supply a simple HDL top-level identifier with --top"
            .to_string()
            .into());
    }
    let ext = driver.constraints();
    if !req.constraints.is_file() || extension(&req.constraints) != ext {
        return Err(format!(
            "{} requires an explicit .{ext} file via --constraints.",
            driver.name()
        )
        .into());
    }
    if !project_input
        && (req.sources.is_empty() || req.sources.iter().any(|p| !p.is_file() || !hdl(p)))
    {
        return Err("Provide existing Verilog, SystemVerilog or VHDL sources."
            .to_string()
            .into());
    }
    let root = new_run_dir("vendor")?;
    let out = root.join("output");
    let mut settings = BTreeMap::new();
    let cmd = command(req, driver, &part, &root, &mut settings)?;
    if cancel.load(Ordering::Relaxed) {
        return Err(Error(EXIT_CANCELLED, "Bitstream build cancelled".into()));
    }
    let proc = run_proc(cmd, Some(cancel), None, &mut |_| {});
    let log = root.join("driver.log");
    fs::write(&log, &proc.output)?;
    if proc.end == ProcEnd::Cancelled || cancel.load(Ordering::Relaxed) {
        return Err(Error(EXIT_CANCELLED, "Bitstream build cancelled".into()));
    }
    if !proc.success() {
        let start = proc.output.len().saturating_sub(1600);
        let tail = String::from_utf8_lossy(&proc.output.as_bytes()[start..]);
        return Err(Error(
            EXIT_BUILD_FAILED,
            format!(
                "{} build failed ({:?}). {}\nSee {}",
                driver.name(),
                proc.end,
                tail.trim(),
                if out.join("build.log").is_file() {
                    out.join("build.log")
                } else {
                    log
                }
                .display()
            ),
        ));
    }
    let name = driver.image(&req.top);
    let image = out.join(&name);
    let meta = fs::symlink_metadata(&image)?;
    if !meta.is_file() || meta.len() == 0 {
        return Err(Error(
            EXIT_BUILD_FAILED,
            "Missing or empty programming image".into(),
        ));
    }
    fs::copy(log, out.join("driver.log"))?;
    let sha256 = sha256_file(&image)?;
    let prom_sha256 = if req.spartan.prom_bin {
        Some(checked_prom_digest(&out)?)
    } else {
        None
    };
    let notices = match driver {
        Backend::Open(flow) => {
            flow.checked_notices(&out, &part, &sha256, req, prom_sha256.as_deref())?
        }
        Backend::Quartus => quartus_notices(&out)?,
        Backend::QuickLogic => quicklogic_notices(&out, req, &part, &name, &sha256)?,
        _ => vec![],
    };
    let report = Report {
        settings,
        notices,
        dir: out,
        device: row.device.clone(),
        part,
        backend: driver.name(),
        top: req.top.clone(),
        image: name,
        bytes: meta.len(),
        sha256,
        prom_sha256,
        elapsed_s: start.elapsed().as_secs_f64(),
        verdict: "Unverified",
        limits: if req.native || driver == Backend::QuickLogic {
            "Open implementation. Check timing, pin assignments and electrical compatibility. No hardware verification."
        } else {
            "External implementation. Check timing, pin assignments and electrical compatibility. No routed equivalence or hardware verification."
        },
    };
    fs::write(
        report.dir.join("bitstream.json"),
        serde_json::to_vec_pretty(&report).map_err(std::io::Error::other)?,
    )?;
    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn catalog() -> Vec<DeviceRow> {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        crate::core::read_devices_checked(root).unwrap()
    }

    #[test]
    fn external_catalog_has_distinct_backend_and_evidence_for_each_device() {
        let mut counts = BTreeMap::new();
        let rows = catalog();
        for row in &rows {
            let Some(tool) = Backend::for_device(row) else {
                assert_ne!(row.status, "external");
                continue;
            };
            assert_eq!(row.status, "external");
            assert_eq!(row.evidence, tool.evidence());
            *counts.entry(tool.name()).or_insert(0) += 1;
            if matches!(tool, Backend::Quartus | Backend::Anlogic | Backend::Radiant) {
                assert!(!row.aliases.is_empty());
                for alias in &row.aliases {
                    let request = Request {
                        device: alias.to_ascii_lowercase(),
                        ..Default::default()
                    };
                    let (found, backend, part) = request.target(&rows).unwrap();
                    assert_eq!((&found.device, backend, &part), (&row.device, tool, alias));
                }
            }
        }
        assert_eq!(
            counts,
            BTreeMap::from([
                ("Quartus", 57),
                ("Vivado", 106),
                ("ISE 14.7", 101),
                ("ISE 10.1", 57),
                ("Tang Dynasty", 5),
                ("Radiant", 9),
                ("Libero SoC", 38),
                ("Efinity", 29),
                ("Achronix ACE", 3),
                ("NanoXplore", 3),
                ("QuickLogic F4PGA", 1),
            ])
        );
    }

    #[test]
    fn open_dispatch_is_exact_and_separate_from_vendor_drivers() {
        let rows = catalog();
        let mut parts = HashSet::new();
        let mut models = 0;
        for row in &rows {
            let Some(driver) = Backend::native_for_device(row) else {
                continue;
            };
            if driver == Backend::QuickLogic {
                continue;
            }
            models += 1;
            if row.flow == "open" {
                assert!(Backend::for_device(row).is_none());
                assert!(synthesis::mapper(row).is_none());
            }
            for code in Backend::native_codes(row) {
                assert!(parts.insert(code.to_ascii_lowercase()), "duplicate {code}");
                for (device, part) in [(code.as_str(), ""), (&row.device, code.as_str())] {
                    let req = Request {
                        device: device.to_ascii_lowercase(),
                        part: part.into(),
                        native: true,
                        ..Default::default()
                    };
                    let (target, tool, exact) = req.target(&rows).unwrap();
                    assert_eq!((&target.device, tool, &exact), (&row.device, driver, code));
                }
            }
        }
        assert_eq!((models, parts.len()), (533, 4846));
        for (device, part) in [
            ("XC6SLX9", ""),
            ("XC6SLX9-TQG144-2", "XC6SLX9-CSG324-2"),
            ("10CL016YU256I7G", "10CL016YU256C8G"),
            ("EP4CE22F17C9", ""),
            ("ATF1504AS-10JU44", "ATF1502AS-10JU44"),
            ("5M240ZT100C9", ""),
            ("LFD2NX-9", "LFD2NX-17-8MG121C"),
            ("XC2C32A", "XC2C32A-6-VQ45"),
            ("XC7VX485T", "XC7VX485TFFG1761-4"),
            ("10M50DA", ""),
            ("EOS-S3-WR42", "EOS-S3-PU64"),
            ("SLG46620V", "SLG46621V"),
        ] {
            let req = Request {
                device: device.into(),
                part: part.into(),
                native: true,
                ..Default::default()
            };
            assert!(req.target(&rows).is_err(), "{device} {part}");
        }
    }

    #[test]
    fn refuse_mismatched_parts_and_cancel_before_running_tools() {
        let rows = catalog();
        for (device, part) in [
            ("XC6SLX9", "xc6slx16-2-tqg144"),
            ("XC6SLX9", "xc6slx9;exit"),
            ("10M50DA", ""),
            ("10M50DAF484C7G", "10CL006YE144C6G"),
            ("HD680", "AC22iHD1000-F53C3"),
            ("NX1H35S", "NX1H35AS"),
            ("EOS-S3", "EOS_S3"),
            ("EOS-S3-PD64", "EOS-S3-WR42"),
            ("NX1H35AS", "NX1H35S"),
            ("Ti60", "Ti600F225"),
            ("T40LP", "T40LP"),
            ("LFD2NX-40", "LFD2NX-17"),
        ] {
            let req = Request {
                device: device.into(),
                part: part.into(),
                ..Default::default()
            };
            assert!(req.target(&rows).is_err(), "{device} {part}");
        }
        assert_eq!(
            run(&Request::default(), &rows, &AtomicBool::new(true))
                .unwrap_err()
                .0,
            EXIT_CANCELLED
        );
    }

    #[test]
    fn spartan_options_only_apply_to_the_open_backend() {
        let mut opts = SpartanOptions::default();
        let driver = Backend::Open(Flow::Spartan);
        assert_eq!(
            (opts.goal(), opts.effort(), opts.clock()),
            ("speed", "normal", "Cclk")
        );
        opts.prom_bin = true;
        assert!(opts.validate(Backend::Ise).is_err());
        assert!(opts.validate(Backend::Open(Flow::Certus)).is_err());
        opts.seed = Some(0);
        assert!(opts.validate(driver).is_err());
        opts.seed = Some(3);
        opts.startup_clk = "invalid".into();
        assert!(opts.validate(driver).is_err());
        opts.startup_clk = "JtagClk".into();
        opts.effort = "high".into();
        assert!(opts.validate(driver).is_ok());
    }

    #[test]
    fn prom_export_requires_the_exact_payload() {
        let dir = test_dir().unwrap();
        let bit = dir.join("design.bit");
        let bin = dir.join("design.bin");
        fs::write(&bit, b"headere\x00\x00\x00\x04data").unwrap();
        assert!(checked_prom_digest(&dir).is_err());
        for raw in [b"" as &[u8], b"ata", b"Data", b"longer than the bitstream"] {
            fs::write(&bin, raw).unwrap();
            assert!(checked_prom_digest(&dir).is_err());
        }
        fs::write(&bin, b"data").unwrap();
        let prom_sha256 = Some(checked_prom_digest(&dir).unwrap());
        let report = Report {
            dir: dir.clone(),
            device: "test".into(),
            part: "test".into(),
            backend: "fixture",
            top: "top".into(),
            image: "design.bit".into(),
            settings: BTreeMap::new(),
            bytes: fs::metadata(&bit).unwrap().len(),
            sha256: sha256_file(&bit).unwrap(),
            prom_sha256,
            elapsed_s: 0.0,
            verdict: "Unverified",
            limits: "fixture",
            notices: vec![],
        };
        let target = dir.join("good");
        report.export(&target).unwrap();
        assert_eq!(fs::read(target.join("design.bin")).unwrap(), b"data");
        fs::write(&bin, b"edit").unwrap();
        let target = dir.join("bad");
        assert!(report.export(&target).is_err());
        assert!(!target.join("design.bin").exists() && !target.join("design.bit").exists());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn native_reports_are_bound_to_target_and_image() {
        let dir = test_dir().unwrap();
        let file = dir.join("summary.json");
        fs::write(
            &file,
            br#"{"part":"GAL20V8B-10LP","fuses":2706,"combinations":128,"sha256":"ab"}"#,
        )
        .unwrap();
        let check =
            |part, hash| Flow::Gal.checked_notices(&dir, part, hash, &Request::default(), None);
        assert!(check("GAL20V8B-10LP", "ab")
            .unwrap()
            .iter()
            .any(|s| s.contains("2706")));
        assert!(check("GAL20V8B-10LP", "ba").is_err());
        assert!(check("ATF16V8B-15PU", "ab").is_err());
        fs::write(&file, br#"{"part":"GAL20V8B-10LP","sha256":"ab"}"#).unwrap();
        assert!(check("GAL20V8B-10LP", "ab").is_err());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn export_checks_the_image_again_and_preserves_existing_files() {
        let dir = test_dir().unwrap();
        let image = dir.join("design.bit");
        fs::write(&image, b"test").unwrap();
        let report = Report {
            dir: dir.clone(),
            device: "test".into(),
            part: "test".into(),
            backend: "fixture",
            top: "top".into(),
            image: "design.bit".into(),
            settings: BTreeMap::new(),
            bytes: 4,
            sha256: sha256_file(&image).unwrap(),
            prom_sha256: None,
            elapsed_s: 0.0,
            verdict: "Unverified",
            limits: "fixture",
            notices: vec![],
        };
        let dest = dir.join("new");
        report.export(&dest).unwrap();
        fs::write(&image, b"changed").unwrap();
        assert!(report.export(&dest).is_err());
        assert_eq!(fs::read(dest.join(&report.image)).unwrap(), b"test");
        let other = dir.join("other");
        assert!(report.export(&other).is_err());
        assert!(!other.join(report.image).exists());
        fs::remove_dir_all(dir).unwrap();
    }
}
