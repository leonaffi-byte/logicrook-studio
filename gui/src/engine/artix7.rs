// SPDX-License-Identifier: MPL-2.0
//! 7-series backend for the OpenXC7 distribution (Himbaechel architecture).
//! The XC7 tools are installed separately from the Lattice bundle.
use super::*;

mod banks;
mod delay;
mod frames;
pub(super) mod library;
mod memory;
mod netlist;
mod parts;
pub(super) mod remap;
mod router;
pub(super) use parts::extension;
pub use parts::{die_name, fabric_database, layout_part, package_file};
mod xdc;
pub(super) use netlist::{initialize, placed_sites, prepare as prepare_netlist, reference};

// Keep the multiplier and its registers in the DSP. Folding a widened
// unsigned add into a signed DSP48E1 post-adder can change high product
// bits. Leave those adders to the ordinary logic mapper.
pub(super) fn synthesis(
    read: &str,
    top: &str,
    flags: &str,
    sources: &[PathBuf],
    library: library::Mode,
    fast_build: bool,
) -> String {
    // Mapping hint only. The DSP-heavy sample retained fewer LUTs with
    // wide mux mapping enabled. Actual inference and checks stay in Yosys.
    let arithmetic = sources
        .iter()
        .any(|p| fs::read_to_string(p).is_ok_and(|s| product_hint(&s)));
    let width = if arithmetic { "" } else { "-nowidelut" };
    let standard = map_luts(read, top, flags, width, None, library);
    if fast_build {
        // Retain ABC9's mapping arguments (including the
        // distributed RAM wire cost). Omit dc2, choice generation and mfs.
        let script = "+&scorr;,&sweep;,&if,{W},{D},{R}";
        format!("scratchpad -set abc9.script {script}; {standard}")
    } else {
        standard
    }
}

// Preserve the same DSP and memory transforms when varying LUT costs.
// Rejoin synth_xilinx at finalize after the alternate ABC9 mapping.
pub(super) fn map_luts(
    read: &str,
    top: &str,
    flags: &str,
    options: &str,
    costs: Option<&str>,
    library: library::Mode,
) -> String {
    let synth = format!("synth_xilinx -family xc7 {options} {flags}");
    let start = if library == library::Mode::OnDemand {
        format!("scratchpad -set fpgaflow.xc7.fast 1; scratchpad -set fpgaflow.xc7.precompiled 1; {synth} -run :coarse")
    } else if library == library::Mode::Precompiled {
        // Replicate synth_xilinx's begin stage. The simulation library
        // still needs its parameterized Verilog bodies and specify paths.
        let check = top.replacen("hierarchy ", "hierarchy -check ", 1);
        format!("read_verilog -lib -specify +/xilinx/cells_sim.v; read_rtlil xc7_xtra.il; {check}; {synth} -run prepare:coarse")
    } else {
        format!("{synth} -run :coarse")
    };
    let finish = match costs {
        None => format!("{synth} -run coarse:"),
        Some(cost) => format!(
            "{synth} -run coarse:map_luts; opt_expr -mux_undef -noclkinv; \
            abc9 -luts {cost}; clean; xilinx_srl -fixed -minlen 3; \
            techmap -map +/xilinx/lut_map.v -map +/xilinx/cells_map.v -D LUT_WIDTH=6; \
            xilinx_dffopt; opt_lut_ins -tech xilinx; {synth} -run finalize:"
        ),
    };
    format!(
        "{read}; {top}; scratchpad -set xilinx_dsp.multonly 1; {start}; \
        scratchpad -unset xilinx_dsp.multonly; xilinx_dsp -family xc7 * t:$add %d; \
        {finish}; flatten -noscopeinfo; check -assert"
    )
}
pub use xdc::package_pins;
pub(super) use xdc::prepare;
pub use xdc::{parse, write};

fn product_hint(source: &str) -> bool {
    source.lines().any(|line| {
        let code = line.split("//").next().unwrap_or("");
        code.contains("DSP48E1")
            || code.match_indices('*').any(|(i, _)| {
                let left = code[..i].trim_end();
                let right = code[i + 1..].trim_start();
                let ident = |text: &str| {
                    text.as_bytes()
                        .first()
                        .is_some_and(|b| b.is_ascii_alphabetic() || *b == b'_')
                };
                let token = left
                    .rsplit(|c: char| !c.is_ascii_alphanumeric() && c != '_')
                    .next()
                    .unwrap_or("");
                (ident(token) || left.ends_with([']', ')']))
                    && (ident(right) || right.starts_with('('))
            })
    })
}

/// Chip planning must use a grade that ships with the selected package.
pub fn default_part(device: &str, package: &str) -> String {
    let grade = crate::core::series7_package(device, package)
        .and_then(|(grades, _)| grades.split(',').next()).unwrap_or("1");
    format!("{}{}-{grade}", device.to_ascii_lowercase(), package.to_ascii_lowercase())
}

pub(super) fn resolve(
    dev: &DeviceRow,
    rest: &str,
    package: Option<String>,
    speed: &str,
) -> Result<PartChoice, String> {
    if dev.status == "blocked" {
        return Err(format!("{} is unavailable. {}", dev.device, dev.blocked_on));
    }
    // Accept both xc7a35tcpg236-1 and the ordering form XC7A35T-1CPG236C.
    let mut suffix = rest.to_ascii_uppercase();
    // XA/XQ use a temperature letter as part of the catalog grade. Preserve
    // that letter in e.g. XA7A35T-1CPG236I -> xa7a35tcpg236-1I.
    let qualified = dev.device.starts_with("XA") || dev.device.starts_with("XQ");
    if qualified && suffix.starts_with('-') {
        let order = &suffix[1..];
        let (speed, body) = order.split_at_checked(1)
            .ok_or_else(|| format!("Invalid qualified 7-series suffix {suffix}"))?;
        let (package, temp) = body.split_at_checked(body.len().saturating_sub(1))
            .filter(|(_, t)| matches!(*t, "I" | "Q" | "M"))
            .ok_or_else(|| format!("Use a catalog grade for {} (package-grade)", dev.device))?;
        suffix = format!("{package}-{speed}{temp}");
    }
    let mut grade = String::new();
    let mut pkg = package;
    if !suffix.is_empty() {
        let (raw, g) = if let Some(order) = suffix.strip_prefix('-') {
            let len = ["1IL", "1Q", "1L", "2L"].iter()
                .find(|grade| order.starts_with(**grade)).map_or(1, |grade| grade.len());
            let rest = order
                .get(len..)
                .ok_or_else(|| format!("Invalid 7-series part suffix {suffix}"))?;
            (rest.trim_end_matches(['C', 'I', 'E']), &order[..len])
        } else {
            suffix.split_once('-').unwrap_or((&suffix, ""))
        };
        let resolved = dev
            .packages
            .iter()
            .find(|p| p.eq_ignore_ascii_case(raw))
            .ok_or_else(|| {
                format!(
                    "{}: invalid package in {suffix}. Choose {}",
                    dev.device,
                    dev.packages.join(", ")
                )
            })?;
        if pkg.as_ref().is_some_and(|p| p != resolved) {
            return Err(format!(
                "The package in the part number ({resolved}) conflicts with the selected package."
            ));
        }
        pkg = Some(resolved.clone());
        if g.is_empty() && suffix.contains('-') {
            return Err("Missing 7-series speed grade".into());
        }
        grade = g.to_string();
    }
    let package =
        pkg.ok_or_else(|| format!("Specify an 7-series package: {}", dev.packages.join(", ")))?;
    let speed = speed.trim().trim_start_matches('-').to_ascii_uppercase();
    if !speed.is_empty() && !grade.is_empty() && speed != grade {
        return Err("The 7-series speed grade conflicts with SPEED in design.cfg".into());
    }
    let grades = crate::core::series7_package(&dev.device, &package)
        .map(|(grades, _)| grades)
        .or_else(|| (dev.flow == "artix7" && !qualified && !dev.device.ends_with('I')).then_some("1,2,2L,3"))
        .filter(|s| !s.is_empty())
        .ok_or_else(|| format!("No routing data for {} {package}", dev.device))?;
    if grade.is_empty() {
        grade = if speed.is_empty() { grades.split(',').next().unwrap().into() } else { speed };
    }
    if !grades.split(',').any(|g| grade == g) {
        return Err(format!("Unsupported {} {package} speed grade '{grade}' (use {grades})", dev.device));
    }
    let part = format!(
        "{}{}-{grade}",
        dev.device.to_ascii_lowercase(),
        package.to_ascii_lowercase()
    );
    let message = parts::reference_part(&part).map(|reference| format!(
        "{part} uses {reference} routing and timing estimates. No speed, voltage or temperature qualification."
    ));
    Ok(PartChoice {
        part,
        package,
        speed: grade,
        message,
    })
}

pub fn root(tc: &NativeToolchain) -> Option<PathBuf> {
    root_with(
        std::env::var_os("FPGAFLOW_OPENXC7"),
        crate::packs::resolve_pack_dir(crate::packs::ToolPack::OpenXc7),
        &tc.root,
        &crate::packs::system_path_dirs(),
        &crate::workspace::config_dir(),
    )
}

pub(crate) fn root_with(
    env_val: Option<std::ffi::OsString>,
    pack_dir: Option<PathBuf>,
    tc_root: &Path,
    path_dirs: &[PathBuf],
    config_dir: &Path,
) -> Option<PathBuf> {
    if let Some(value) = env_val.filter(|s| !s.is_empty()) {
        return crate::packs::trusted_env_dir_path(&PathBuf::from(value));
    }
    if let Some(pack) = pack_dir.and_then(|p| crate::packs::trusted_env_dir_path(&p)) {
        return Some(pack);
    }
    let local = tc_root.join("openxc7");
    if let Some(valid) = crate::packs::trusted_env_dir_path(&local) {
        return Some(valid);
    }
    if let Ok(config) = fs::read_to_string(tc_root.join("openxc7.path")) {
        let path = PathBuf::from(config.trim());
        if let Some(valid) = crate::packs::trusted_env_dir_path(&path) {
            return Some(valid);
        }
    }
    if let Some(prefix) = crate::packs::find_prefix_in_path_dirs("nextpnr-xilinx", path_dirs, |p| {
        crate::packs::validate_pack_dir(crate::packs::ToolPack::OpenXc7, p).is_ok()
    }) {
        return Some(prefix);
    }
    if crate::chipdb::is_trusted_absolute_env_path(config_dir) {
        let legacy = config_dir.join("openxc7");
        if let Some(valid) = crate::packs::trusted_env_dir_path(&legacy) {
            return Some(valid);
        }
    }
    None
}

pub fn database(root: &Path) -> PathBuf {
    root.join("share/nextpnr/external/prjxray-db/artix7")
}

fn tool(root: &Path, name: &str) -> PathBuf {
    root.join("bin")
        .join(format!("{name}{}", std::env::consts::EXE_SUFFIX))
}

pub const KIT_NAME: &str = "OpenXC7 (Xilinx 7-series)";

pub(super) fn status(tc: &NativeToolchain) -> DoctorItem {
    let missing = || DoctorItem {
        name: KIT_NAME.to_string(),
        ok: false,
        detail: "Optional. Install/link via Settings > Databases & Packs (`fpgaflow pack link openxc7 <dir>`) or set FPGAFLOW_OPENXC7.".to_string(),
    };
    let Some(folder) = root(tc) else {
        return missing();
    };
    let present = crate::packs::validate_pack_dir(crate::packs::ToolPack::OpenXc7, &folder).is_ok()
        && database(&folder).is_dir()
        && ["50", "100", "200"].iter().any(|d| {
            folder
                .join(format!(
                    "share/nextpnr/himbaechel/xilinx/chipdb-xc7a{d}t.bin"
                ))
                .is_file()
        });
    let driver = router::select(tc, &folder);
    DoctorItem {
        name: KIT_NAME.to_string(),
        ok: present && driver.is_ok(),
        detail: if present {
            match driver {
                Ok(driver) => format!("{} ({})", folder.display(), driver.detail),
                Err(error) => error,
            }
        } else {
            missing().detail
        },
    }
}

pub(super) struct Tools {
    delay_key: Option<delay::Key>,
    pub pnr: PathBuf,
    pub router_detail: &'static str,
    chipdb_override: Option<PathBuf>,
    pins: PathBuf,
    pub pack: PathBuf,
    pub part: String,
    pub db: PathBuf,
    pub root: PathBuf,
}

impl Tools {
    pub fn find(tc: &NativeToolchain, choice: &PartChoice) -> Result<Self, String> {
        let root = root(tc).ok_or_else(|| {
            "OpenXC7 not found. Install or link the openxc7 pack (`fpgaflow pack link openxc7 <dir>`) or set FPGAFLOW_OPENXC7.".to_string()
        })?;
        let path = std::path::absolute(&root).map_err(|_| format!(
            "OpenXC7 not found at {}. Install or link the openxc7 pack (`fpgaflow pack link openxc7 <dir>`) or set FPGAFLOW_OPENXC7.", root.display()))?;
        let db = fabric_database(&path, &tc.root, &choice.part);
        let part = choice.part.clone();
        let die = die_name(&part).ok_or_else(|| format!("Unsupported 7-series die in {part}"))?;
        let driver = router::select(tc, &path)?;
        if parts::needs_extension(&part) && (!driver.extended
            || (part.starts_with("xc7z") && !router::has_zynq_extension(&tc.root))) {
            return Err(format!(
                "{part} requires the LogicRook shared-die router. Build scripts/build_artix7_router.py and use auto or optimized router selection."
            ));
        }
        if die == "xc7k325t" && layout_part(&part) != part
            && (!driver.optimized || !router::has_kintex_bonds(&tc.root)) {
            return Err(format!("{part} requires shared Kintex package support. Run scripts/build_artix7_router.py and select auto or optimized."));
        }
        let pins = package_file(&tc.root, &db, &part)?;
        let chipdb = if die == "xc7s25" && parts::needs_extension(&part) {
            router::small_database(&tc.root, &pins)?
        } else if let Some(folder) = extension(&tc.root, die) {
            let reference = parts::reference_part(&part);
            router::extra_database(&tc.root, folder, die, reference.as_deref().unwrap_or(&part), driver.optimized)?
        } else {
            path.join("share/nextpnr/himbaechel/xilinx")
                .join(format!("chipdb-{die}.bin"))
        };
        let layout = db.join(layout_part(&part));
        let pnr = driver.exe;
        let pack = tool(&path, "xc7frames2bit");
        for file in [
            &chipdb,
            &pnr,
            &pack,
            &tool(&path, "bitread"),
            &path.join("libexec/fasm2frames"),
            &layout.join("part.yaml"),
            &pins,
        ] {
            if !file.is_file() {
                return Err(format!(
                    "OpenXC7 for {part} is missing {}. Check FPGAFLOW_OPENXC7.",
                    file.display()
                ));
            }
        }
        Ok(Self {
            delay_key: delay::cache_key(&part, &pnr, &chipdb),
            pnr,
            router_detail: if driver.optimized && !part.starts_with("xc7a") {
                "LogicRook optimized 7-series router"
            } else {
                driver.detail
            },
            chipdb_override: driver.optimized.then_some(chipdb),
            pins,
            pack,
            db,
            root: path,
            part,
        })
    }

    /// Only pair products with the verified router containing cascade timing.
    /// Earlier synthesis tools ignore the optional scratchpad flag.
    pub fn times_product_pairs(&self) -> bool {
        self.chipdb_override.is_some() && router::product_timing(&self.pnr)
    }

    /// Older builds and stock OpenXC7 only understand the generic options.
    pub fn fast_route(&self, c: &mut Command, shared_enables: bool) {
        c.args([
            "--placer-heap-alpha",
            "0.8",
            "--placer-heap-critexp",
            "3",
            "--router2-alt-weights",
        ]);
        if shared_enables {
            // Allow routing space around dense register banks. Reduce
            // timing attraction so shared controls can stay near their loads.
            c.args(["--placer-heap-beta", "0.38", "--placer-heap-timingweight", "5"]);
        }
        if self.chipdb_override.is_some() && router::fast_placement(&self.pnr) {
            c.args(["-o", "fast-build=1"]);
        }
    }

    pub fn route(&self, c: &mut Command, dir: &Path, seed: u32) {
        self.delay_arg(c, dir, seed);
        if let Some(chipdb) = &self.chipdb_override {
            c.arg("--chipdb").arg(chipdb);
        }
        // Use paths relative to the job directory. Do not send a shell or Tcl interpreter a path.
        let reference = parts::reference_part(&self.part);
        c.args([
            "--device",
            reference.as_deref().unwrap_or(&self.part),
            "-o",
            "xdc=pins.xdc",
            "-o",
            &format!("fasm=s{seed}.fasm"),
        ])
        .arg("--report")
        .arg(dir.join(format!("s{seed}.report.json")));
    }

    fn python(&self) -> Command {
        let exe = std::env::var_os("OPENXC7_PYTHON").unwrap_or_else(|| {
            if cfg!(windows) {
                "python".into()
            } else {
                "python3".into()
            }
        });
        let mut c = Command::new(exe);
        c.env("PYTHONPATH", self.root.join("lib/python3.12/site-packages"))
            .env("PYTHONDONTWRITEBYTECODE", "1")
            .arg(self.root.join("libexec/fasm2frames"));
        c
    }

    // Decode using the part-specific frame layout. A successful tool exit or nonempty
    // .bit alone is insufficient: compare every frame address, word index and bit.
    fn compare_frames(
        &self,
        dir: &Path,
        frames: Option<&frames::FrameSet>,
    ) -> Result<usize, String> {
        use std::io::BufRead;
        let file = |name| {
            fs::File::open(dir.join(name))
                .map(BufReader::new)
                .map_err(|e| format!("{name}: {e}"))
        };
        let hex = |s: &str| {
            u32::from_str_radix(s.trim_start_matches("0x"), 16)
                .map_err(|_| format!("Invalid frame number: {s}"))
        };
        let mut expected = if let Some(data) = frames {
            data.expected()
        } else {
            let mut expected = HashMap::new();
            for row in file("design.frames")?.lines() {
                let row = row.map_err(|e| e.to_string())?;
                let (a, words) = row
                    .split_once(char::is_whitespace)
                    .ok_or("Malformed configuration frame")?;
                let address = hex(a)?;
                let mut count = 0;
                for raw in words.trim().split(',') {
                    let word = hex(raw)?;
                    if word != 0 && expected.insert((address, count), word).is_some() {
                        return Err("Duplicate configuration word".into());
                    }
                    count += 1;
                }
                if count != 101 {
                    return Err(format!("Expected 101 words per 7-series frame, got {count}"));
                }
            }
            expected
        };
        let mut count = 0;
        for line in file("readback.txt")?.lines() {
            let line = line.map_err(|e| e.to_string())?;
            let Some(bits) = line.strip_prefix("bit_") else {
                continue;
            };
            let mut fields = bits.split('_');
            let address = hex(fields.next().unwrap_or(""))?;
            let mut number = || {
                fields
                    .next()
                    .and_then(|n| n.parse::<u32>().ok())
                    .ok_or("Invalid bitread coordinate")
            };
            let w = number()?;
            let b = number()?;
            if b >= 32 || w >= 101 || fields.next().is_some() {
                return Err("Invalid bitread coordinate".into());
            }
            let Some(word) = expected.get_mut(&(address, w)) else {
                return Err(format!("Unexpected {line} in image"));
            };
            if *word & (1 << b) == 0 {
                return Err(format!("Unexpected {line} in image"));
            }
            *word &= !(1 << b);
            count += 1;
        }
        if count == 0 || expected.values().any(|word| *word != 0) {
            return Err("Bitstream has missing configuration bits".into());
        }
        Ok(count)
    }

    pub(super) fn pack_checked<R: Fn()>(
        &self,
        ctx: &Ctx<'_, R>,
        dir: &Path,
    ) -> Result<ProcOutcome, Stop> {
        let mode = std::env::var("FPGAFLOW_OPENXC7_ASSEMBLER").unwrap_or_else(|_| "auto".into());
        if !matches!(mode.as_str(), "auto" | "reference" | "compare") {
            return Err(Stop::Refused(
                "FPGAFLOW_OPENXC7_ASSEMBLER must be auto, reference or compare".into(),
            ));
        }
        let start = std::time::Instant::now();
        let mut log = String::new();
        let mut native = None;
        let layout = layout_part(&self.part);
        if mode != "reference" {
            let die =
                die_name(&self.part).ok_or_else(|| Stop::Refused("Unknown 7-series die".into()))?;
            match frames::assemble(&self.root, &self.db, &layout, die, &dir.join("design.fasm")) {
                Ok(frames) => {
                    log.push_str(&format!(
                        "Native FASM conversion in {:.3} s.\n",
                        start.elapsed().as_secs_f64()
                    ));
                    native = Some(frames);
                }
                Err(e) if mode == "compare" => {
                    return Err(Stop::Refused(format!(
                        "Native FASM conversion failed during comparison: {e}"
                    )))
                }
                Err(e) => log.push_str(&format!("Using the reference assembler: {e}\n")),
            }
        }
        if ctx.cancelled() {
            return Err(Stop::Cancelled);
        }
        let frames_file = dir.join("design.frames");
        if native.is_none() || mode == "compare" {
            let mut convert = self.python();
            convert
                .current_dir(dir)
                .arg("--db-root")
                .arg(&self.db)
                .arg("--part")
                .arg(&layout)
                .args(["design.fasm", "design.frames"]);
            let reference_start = std::time::Instant::now();
            let mut result = ctx.run(convert, Some(Duration::from_secs(300)))?;
            if !result.success() {
                result.output = format!(
                    "{log}FASM conversion failed. Check OPENXC7_PYTHON and the OpenXC7 installation.\n{}",
                    result.output
                );
                return Ok(result);
            }
            log.push_str(&format!(
                "Reference FASM conversion in {:.3} s.\n",
                reference_start.elapsed().as_secs_f64()
            ));
            if result.output.contains("frame_set: invalid word address") {
                return Err(Stop::Refused(format!(
                    "OpenXC7 could not encode a configuration word. Check the I/O pins and database. No bitstream generated.\n{}",
                    result.output
                )));
            }
            log.push_str(&result.output);
            if let Some(frames) = &native {
                let reference = fs::read(&frames_file).map_err(|e| Stop::Refused(e.to_string()))?;
                if !frames::same_frames(&frames.encode(), &reference) {
                    return Err(Stop::Refused("Native frames differ from the reference assembler. No bitstream generated.".into()));
                }
                log.push_str("Native and reference frames matched exactly.\n");
            }
        }
        let yaml = parts::pack_layout(&self.db, &self.part, dir).map_err(Stop::Refused)?;
        let mut image = None;
        if let Some(frames) = &native {
            let start = std::time::Instant::now();
            match frames.image(&self.part, &yaml) {
                Ok(bytes) => {
                    log.push_str(&format!(
                        "Native image packing in {:.3} s.\n",
                        start.elapsed().as_secs_f64()
                    ));
                    image = Some(bytes);
                }
                Err(e) if mode == "compare" => {
                    return Err(Stop::Refused(format!(
                        "Native image packing failed during comparison: {e}"
                    )))
                }
                Err(e) => {
                    log.push_str(&format!("Using reference image packer: {e}\n"));
                    fs::write(&frames_file, frames.encode())
                        .map_err(|e| Stop::Refused(format!("Cannot write 7-series frames: {e}")))?;
                }
            }
        }
        if image.is_none() || mode == "compare" {
            let reference = if image.is_some() {
                "reference.bit"
            } else {
                "design.bit"
            };
            let mut pack = Command::new(&self.pack);
            pack.current_dir(dir)
                .args(["--part_name", &self.part, "--part_file"])
                .arg(&yaml)
                .args(["--frm_file", "design.frames", "--output_file", reference]);
            let start = std::time::Instant::now();
            let mut result = ctx.run(pack, Some(Duration::from_secs(120)))?;
            if !result.success() {
                result.output.insert_str(0, &log);
                return Ok(result);
            }
            log.push_str(&format!(
                "Reference image packing in {:.3} s.\n",
                start.elapsed().as_secs_f64()
            ));
            log.push_str(&result.output);
            if let Some(bytes) = &image {
                let path = dir.join(reference);
                let check = fs::read(&path).map_err(|e| Stop::Refused(e.to_string()))?;
                let _ = fs::remove_file(path);
                if !frames::same_image(&self.part, bytes, &check) {
                    return Err(Stop::Refused(
                        "Packed 7-series images differ outside their timestamps.".into(),
                    ));
                }
                log.push_str("Native and reference bitstreams matched outside timestamps.\n");
            }
        }
        if ctx.cancelled() {
            return Err(Stop::Cancelled);
        }
        if let Some(bytes) = image {
            fs::write(dir.join("design.bit"), bytes)
                .map_err(|e| Stop::Refused(format!("Cannot write 7-series bitstream: {e}")))?;
        }
        let mut packed = ProcOutcome {
            end: ProcEnd::Exited(0),
            output: log,
        };
        use std::io::Read;
        let mut prefix = Vec::with_capacity(1024);
        fs::File::open(dir.join("design.bit"))
            .and_then(|file| file.take(1024).read_to_end(&mut prefix))
            .map_err(|e| Stop::Refused(format!("Cannot read packed 7-series image: {e}")))?;
        parts::verify_header(&self.part, &prefix).map_err(Stop::Refused)?;
        packed
            .output
            .push_str(&format!("\nPart name and IDCODE matched {}.\n", self.part));
        let mut decode = Command::new(tool(&self.root, "bitread"));
        decode
            .current_dir(dir)
            .arg("--part_file")
            .arg(&yaml)
            .args(["-z", "-y", "design.bit"]);
        let output =
            fs::File::create(dir.join("readback.txt")).map_err(|e| Stop::Refused(e.to_string()))?;
        let read = run_proc_stdout_to(
            decode,
            output,
            Some(ctx.cancel),
            Some(Duration::from_secs(120)),
        );
        if read.end == ProcEnd::Cancelled {
            return Err(Stop::Cancelled);
        }
        if !read.success() {
            return Ok(read);
        }
        match self.compare_frames(dir, native.as_ref()) {
            Ok(n) => packed.output.push_str(&format!(
                "\nImage readback matched all {n} configuration bits for {}.\n",
                self.part
            )),
            Err(message) => {
                packed.end = ProcEnd::Exited(1);
                packed.output = format!("Image readback failed: {message}");
            }
        }
        Ok(packed)
    }
}

/// Count recognized product paths separately from placed DSPs. Older
/// routers and other DSP modes may leave paths out of the clock estimate.
pub(super) fn product_timing_note(log: &str, total: u64) -> Option<String> {
    if total == 0 {
        return None;
    }
    let counts = log.lines().find_map(|line| {
        let fields = line.strip_prefix("Info: DSP48E1 timing: ")?;
        let (slices, rest) = fields.split_once(" slices, ")?;
        let (pairs, _) = rest.split_once(" cascades ")?;
        let slices = slices.parse::<u64>().ok()?;
        let pairs = pairs.parse::<u64>().ok()?;
        (slices <= total && pairs <= slices / 2).then_some((slices, pairs))
    });
    let (slices, pairs) = counts.unwrap_or_default();
    if slices < total {
        return Some(format!(
            "DSP48E1 timing is incomplete. The router reported registered product timing for {slices} of {total} DSPs. Missing paths can make the clock estimate too high."
        ));
    }
    let slice = if slices == 1 { "slice" } else { "slices" };
    let cascade = if pairs == 1 { "cascade" } else { "cascades" };
    Some(format!(
        "DSP48E1 timing includes {slices} {slice}, {pairs} {cascade} (Yosys xc7 setup and max delays). Verify board timing independently."
    ))
}

pub(super) fn save_metrics(rep: &mut BuildReport, seed: u32) -> Result<(), String> {
    let input = rep.out_dir.join(format!("s{seed}.report.json"));
    let bytes = fs::read(input).map_err(|e| format!("Missing OpenXC7 routing report: {e}"))?;
    let data: Value =
        serde_json::from_slice(&bytes).map_err(|e| format!("Invalid routing report: {e}"))?;
    let items = data["utilization"]
        .as_object()
        .ok_or("Missing OpenXC7 utilization data")?;
    rep.utilization = items
        .iter()
        .filter_map(|(name, usage)| {
            let used = usage["used"].as_u64()?;
            let total = usage["available"].as_u64()?;
            if total == 0 || used == 0 && !matches!(name.as_str(), "SLICE_FFX" | "SLICE_LUTX") {
                return None;
            }
            Some(crate::core::UtilItem {
                name: name.clone(),
                used,
                total,
                pct: (used * 100 / total) as u32,
            })
        })
        .collect();
    rep.utilization.sort_by_key(|r| match r.name.as_str() {
        "SLICE_LUTX" => 0,
        "SLICE_FFX" => 1,
        "DSP48E1_DSP48E1" | "DSP48E1" => 2,
        n if n.starts_with("RAMB") => 3,
        "CARRY4" => 4,
        _ => 5,
    });
    fs::write(rep.out_dir.join("route.report.json"), bytes).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reports_dsp_coverage_against_the_placed_count() {
        let log = "Info: DSP48E1 timing: 2 slices, 1 cascades (Yosys xc7 setup and max delays)";
        assert_eq!(product_timing_note("", 0), None);
        assert!(product_timing_note(log, 2).unwrap().contains("1 cascade ("));
        assert!(product_timing_note(log, 3).unwrap().contains("2 of 3"));
        assert!(product_timing_note("", 1).unwrap().contains("0 of 1"));
        let invalid = log.replace("1 cascades", "2 cascades");
        assert!(product_timing_note(&invalid, 2)
            .unwrap()
            .contains("incomplete"));
    }

    #[test]
    fn frame_readback_rejects_corruption_and_omissions() {
        let dir = std::env::temp_dir().join(format!("fpgaflow-readback-{}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let tools = Tools {
            delay_key: None,
            pnr: PathBuf::new(),
            router_detail: "test",
            chipdb_override: None,
            pins: PathBuf::new(),
            pack: PathBuf::new(),
            part: String::new(),
            db: PathBuf::new(),
            root: PathBuf::new(),
        };
        let frames = dir.join("design.frames");
        let decoded = dir.join("readback.txt");
        fs::write(&frames, format!("0x10 0x80000001{}\n", ",0".repeat(100))).unwrap();
        let good = "bit_00000010_000_00\nbit_00000010_000_31\n";
        fs::write(&decoded, good).unwrap();
        assert_eq!(tools.compare_frames(&dir, None), Ok(2));
        for bad in [
            "bit_00000010_000_00\n",
            "bit_00000010_000_32\n",
            "bit_00000010_000_01\n",
            "bit_00000011_000_00\n",
        ] {
            fs::write(&decoded, bad).unwrap();
            assert!(tools.compare_frames(&dir, None).is_err());
        }
        fs::remove_file(decoded).unwrap();
        fs::remove_file(frames).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn fast_build_preserves_abc9_costs_and_dsp_safeguards() {
        for mode in [library::Mode::OnDemand, library::Mode::Reference, library::Mode::Precompiled] {
            let script = |fast| synthesis("read_verilog a.v", "hierarchy -top a", "-top a", &[], mode, fast);
            let fast = script(true);
            assert!(fast.starts_with("scratchpad -set abc9.script +&scorr;,&sweep;,&if,{W},{D},{R}; "));
            assert!(fast.ends_with(&script(false)));
            assert!(fast.contains("xilinx_dsp -family xc7 * t:$add %d"));
            assert!(!script(false).contains("abc9.script"));
        }
    }

    #[test]
    fn distinguish_multiply_from_constant_offsets_and_sensitivity_lists() {
        assert!(product_hint("assign p = coeff[i] * sample;"));
        assert!(product_hint("assign p = a1*b;"));
        assert!(!product_hint("always @(*) data = x[8 * i +: 8]; // a*b"));
    }

    #[test]
    fn series7_order_codes_preserve_the_die_package_and_grade() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let rows = crate::core::read_devices_checked(root).unwrap();
        for (name, part, die) in [
            ("XC7S50-1ILCSGA324C", "xc7s50csga324-1IL", "xc7s50"),
            ("xc7s6cpga196-1Q", "xc7s6cpga196-1Q", "xc7s15"),
            ("XC7K355T-2LFFV901I", "xc7k355tffv901-2L", "xc7k355t"),
            ("xc7k410tfbg676-3", "xc7k410tfbg676-3", "xc7k410t"),
            ("XC7K420T-2LFFG1156I", "xc7k420tffg1156-2L", "xc7k480t"),
            ("xc7z012sclg485-1", "xc7z012sclg485-1", "xc7z015"),
            ("XC7Z014S-2CLG400I", "xc7z014sclg400-2", "xc7z020"),
            ("xc7z035ffg900-2", "xc7z035ffg900-2", "xc7z045"),
        ] {
            let (device, rest) = resolve_device(&rows, name).unwrap();
            assert_eq!(resolve(device, &rest, None, "").unwrap().part, part);
            assert_eq!(die_name(part), Some(die));
        }
        let (d, _) = resolve_device(&rows, "XC7K325T").unwrap();
        assert_eq!(resolve(d, "ffg676-2", None, "").unwrap().part, "xc7k325tffg676-2");
        assert_eq!(layout_part("xc7k325tfbv676-2L"), "xc7k325tffg676-1");
        assert_eq!(layout_part("xc7k325tfbg900-1"), "xc7k325tffg900-2");
        assert!(resolve(d, "fbg900-1IL", None, "").is_err());
        assert_eq!(crate::core::series7_package("XC7Z035","FFG900").unwrap().1.split(',').count(),12);
        assert_eq!(crate::core::series7_package("XC7K410T", "FFG900").unwrap().0, "1,2,2L,3");
        assert_eq!(parts::idcode("xc7k410t"), Some(0x03656093));
        assert_eq!(parts::idcode("xc7k355t"), Some(0x03747093));
        assert!(fabric_database(root, root, "xc7k355tffg901-1").ends_with("xc7-kintex/kintex7"));
        assert!(!crate::core::artix_io_banks("XC7K410T","FFG900").is_empty());
        assert_ne!(parts::idcode("xc7s6"), parts::idcode("xc7s15"));
    }

    #[test]
    fn qualified_targets_keep_their_own_identity_and_use_exact_bonds() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let devices = crate::core::read_devices_checked(root).unwrap();
        let mut count = 0;
        for [model, pkg, grades, _, device, package, speeds] in crate::core::qualified_series7() {
            let pins = crate::core::artix_io_banks(model, pkg);
            assert!(!pins.is_empty());
            assert_eq!(pins, crate::core::artix_io_banks(device, package));
            assert_eq!(grades.split(',').count(), speeds.split(',').count());
            for (grade, speed) in grades.split(',').zip(speeds.split(',')) {
                let code = format!("{model}{pkg}-{grade}");
                let (row, rest) = resolve_device(&devices, &code).unwrap();
                let target = resolve(row, &rest, None, "").unwrap();
                assert_eq!(target.part.to_ascii_uppercase(), code);
                let reference = parts::reference_part(&target.part).unwrap();
                assert_eq!(reference.to_ascii_uppercase(), format!("{device}{package}-{speed}"));
                assert!(parts::idcode(&target.part).is_some());
                assert_eq!(parts::idcode(&target.part), parts::idcode(&reference));
                assert_eq!(layout_part(&target.part), layout_part(&reference));
                count += 1;
            }
        }
        assert_eq!(count, 287);
        let (row, rest) = resolve_device(&devices, "XC7A12TI-1LCPG238I").unwrap();
        let part = resolve(row, &rest, None, "").unwrap().part;
        assert_eq!(part, "xc7a12ticpg238-1L");
        assert!(package_file(root, root, &part).unwrap().ends_with("xc7-router/cpg238.csv"));
        let (row, rest) = resolve_device(&devices, "XA7A35T-1CPG236I").unwrap();
        assert_eq!(resolve(row, &rest, None, "").unwrap().part, "xa7a35tcpg236-1I");
        for invalid in ["XC7A35TICPG236-2L", "XC7Z020ICLG484-2", "XC7K325TIFFG900-1L",
                        "XA7A35TCPG236-3", "XA7A35T-1CPG236C", "XQ7K325TRF900-1ML",
                        "XQ7Z020CLG400-2I", "XQ7K410TRF676-2"] {
            let (row, rest) = resolve_device(&devices, invalid).unwrap();
            assert!(resolve(row, &rest, None, "").is_err());
            assert_eq!(parts::reference_part(invalid), None);
        }
    }

    #[test]
    fn artix_part_number_formats_and_conflicts() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let devices = crate::core::read_devices_checked(root).unwrap();
        let artix: Vec<_> = devices.iter()
            .filter(|d| d.flow == "artix7" && d.device.starts_with("XC") && d.device.ends_with('T')).collect();
        assert_eq!(artix.len(), 8);
        let available: Vec<_> = artix.iter().filter(|d| d.status != "blocked").collect();
        assert_eq!(available.len(), 8);
        assert_eq!(
            available.iter().map(|d| d.packages.len()).sum::<usize>(),
            35
        );
        for (name, suffix, die) in [
            ("XC7A12T-1CPG238C", "xc7a12tcpg238-1", "xc7s25"),
            ("xc7a25tcsg325-3", "xc7a25tcsg325-3", "xc7s25"),
            ("XC7A15T-1CPG236C", "xc7a15tcpg236-1", "xc7a50t"),
            ("xc7a75tfgg676-2L", "xc7a75tfgg676-2L", "xc7a100t"),
        ] {
            let (device, rest) = resolve_device(&devices, name).unwrap();
            assert_eq!(resolve(device, &rest, None, "").unwrap().part, suffix);
            assert_eq!(die_name(suffix), Some(die));
        }
        let d = artix.into_iter().find(|d| d.device == "XC7A35T").unwrap();
        for (suffix, part) in [
            ("cpg236-1", "xc7a35tcpg236-1"),
            ("-1CPG236C", "xc7a35tcpg236-1"),
            ("-2LCSG324I", "xc7a35tcsg324-2L"),
        ] {
            assert_eq!(resolve(d, suffix, None, "").unwrap().part, part);
        }
        assert!(resolve(d, "cpg236-1", Some("FTG256".into()), "").is_err());
        assert!(resolve(d, "cpg236-1", None, "3").is_err());
        assert!(resolve(d, "bad-1", None, "").is_err());
        assert!(resolve(d, "cpg236-4", None, "").is_err());
        assert_eq!(die_name("xc7a35tcpg236-1"), Some("xc7a50t"));
    }

    #[test]
    fn root_discovery_precedence_env_over_pack_over_bundled_over_path() {
        let base = new_run_dir("xc7_prec").unwrap();
        let write_exe = |p: PathBuf| {
            fs::write(&p, b"").unwrap();
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
            }
        };
        let make = |name: &str| {
            let d = base.join(name);
            fs::create_dir_all(d.join("bin")).unwrap();
            fs::create_dir_all(d.join("libexec")).unwrap();
            fs::create_dir_all(d.join("share/nextpnr/external/prjxray-db/artix7/xc7a35tcpg236-1")).unwrap();
            fs::create_dir_all(d.join("share/nextpnr/himbaechel/xilinx")).unwrap();
            write_exe(d.join(format!("bin/nextpnr-xilinx{}", std::env::consts::EXE_SUFFIX)));
            write_exe(d.join(format!("bin/xc7frames2bit{}", std::env::consts::EXE_SUFFIX)));
            write_exe(d.join(format!("bin/bitread{}", std::env::consts::EXE_SUFFIX)));
            fs::write(d.join("libexec/fasm2frames"), b"").unwrap();
            fs::write(d.join("share/nextpnr/external/prjxray-db/artix7/xc7a35tcpg236-1/part.yaml"), b"").unwrap();
            fs::write(d.join("share/nextpnr/himbaechel/xilinx/chipdb-xc7a50t.bin"), b"").unwrap();
            d
        };
        let env_d = make("env");
        let pack_d = make("pack");
        let path_d = make("path");
        let tc = base.join("tc");
        let cfg = base.join("cfg");
        fs::create_dir_all(&tc).unwrap();
        let path_dirs = vec![path_d.join("bin")];

        // PATH fallback
        assert_eq!(root_with(None, None, &tc, &path_dirs, &cfg), Some(path_d));
        // Bundled beats PATH
        let bundled = make("tc/openxc7");
        assert_eq!(root_with(None, None, &tc, &path_dirs, &cfg), Some(bundled));
        // Managed/linked pack beats bundled and PATH
        assert_eq!(root_with(None, Some(pack_d.clone()), &tc, &path_dirs, &cfg), Some(pack_d.clone()));
        // Env var beats pack, bundled and PATH
        assert_eq!(
            root_with(Some(env_d.as_os_str().to_os_string()), Some(pack_d.clone()), &tc, &path_dirs, &cfg),
            Some(env_d.clone())
        );
        // Relative or '..' env overrides and relative config_dir return None (never PathBuf::new()).
        assert_eq!(
            root_with(Some(std::ffi::OsString::from(".")), Some(pack_d.clone()), &tc, &path_dirs, &cfg),
            None
        );
        assert_eq!(
            root_with(Some(env_d.join("..").join("env").into_os_string()), Some(pack_d), &tc, &path_dirs, &cfg),
            None
        );
        assert_eq!(root_with(None, None, &base.join("empty_tc"), &[], Path::new(".")), None);
        let _ = fs::remove_dir_all(&base);
    }
}
