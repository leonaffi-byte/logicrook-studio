// SPDX-License-Identifier: MPL-2.0
//! Technology mapping without physical implementation. These results never
//! enter the verified-build cache, timing reports or programming workflow.
use super::*;

const LIMITS: &str =
    "Family-level netlist only. No device fit, pin, timing, bitstream or hardware checks.";

// Use a closed set of Yosys passes. Never interpolate an untrusted table
// entry into a command without checking its complete spelling.
fn family_pass(key: &str) -> Option<String> {
    Some(match key {
        "xcup" | "xcu" | "xc7" | "xc6s" | "xc6v" | "xc5v" | "xc4v" | "xc3sda" | "xc3sa"
        | "xc3se" | "xc3s" | "xc2vp" | "xc2v" | "xcve" | "xcv" => {
            format!("synth_xilinx -family {key}")
        }
        "max10" | "cyclone10lp" | "cycloneiv" | "cycloneive" => {
            format!("synth_intel -family {key}")
        }
        "achronix" | "anlogic" | "efinix" | "sf2" => format!("synth_{key}"),
        "efinix_logic" => "synth_efinix -nobram".into(),
        "lifcl" | "lfd2nx" => format!("synth_lattice -family {key}"),
        "t40lp" | "t16ffc" => format!("synth_analogdevices -tech {key}"),
        "polarfire" => format!("synth_microchip -family {key}"),
        "medium" | "large" | "ultra" => format!("synth_nanoxplore -family {key}"),
        "pp3" | "qlf_k6n10f" => format!("synth_quicklogic -family {key}"),
        _ => return None,
    })
}

pub(crate) fn extend(rows: &mut Vec<DeviceRow>) -> Result<(), String> {
    // The legacy table lists this device as blocked for lack of routing data.
    // The native catalog has a separate synthesis-only entry for it.
    rows.retain(|d| !(d.status == "blocked" && d.device == "LFD2NX-17"));
    let mut names: HashSet<_> = rows
        .iter()
        .flat_map(|d| std::iter::once(&d.device).chain(&d.aliases))
        .map(|name| name.to_ascii_lowercase())
        .collect();
    for (vendor, data) in [
        ("intel", include_str!("../../../lib/synth_intel.tsv")),
        ("xilinx", include_str!("../../../lib/synth_xilinx.tsv")),
        ("other", include_str!("../../../lib/synth_other.tsv")),
    ] {
        let mut lines = data
            .lines()
            .filter(|s| !s.is_empty() && !s.starts_with('#'));
        if lines.next() != Some("family\tdevice\taliases\tyfam") {
            return Err(format!("synth_{vendor}.tsv: invalid header"));
        }
        for line in lines {
            let fields: Vec<_> = line.split('\t').collect();
            let [family, device, aliases, yfam] = fields.as_slice() else {
                return Err(format!(
                    "synth_{vendor}.tsv: expected four columns in {line}"
                ));
            };
            if family.is_empty() || family_pass(yfam).is_none() {
                return Err(format!(
                    "synth_{vendor}.tsv: invalid mapper or family for {device}"
                ));
            }
            let mut aliases: Vec<_> = aliases
                .split(',')
                .filter(|s| *s != "-")
                .map(String::from)
                .collect();
            if matches!(*yfam, "lifcl" | "lfd2nx") {
                aliases.extend(
                    vendor::radiant_codes(device)
                        .split(',')
                        .filter(|a| !a.is_empty())
                        .map(String::from),
                );
            }
            if *device == "EOS-S3" {
                aliases.extend(vendor::EOS_PARTS.iter().map(|p| p.to_string()));
            }
            for name in std::iter::once(*device).chain(aliases.iter().map(String::as_str)) {
                if name.is_empty()
                    || name == "-"
                    || name.trim() != name
                    || !names.insert(name.to_ascii_lowercase())
                {
                    return Err(format!(
                        "synth_{vendor}.tsv: invalid or duplicate target '{name}'"
                    ));
                }
            }
            let mut row = DeviceRow {
                family: family.to_string(),
                device: device.to_string(),
                aliases,
                flow: "synth".into(),
                yfam: yfam.to_string(),
                status: "synth-only".into(),
                build: "no".into(),
                check: "no".into(),
                formal: "no".into(),
                timer: "no".into(),
                limits: LIMITS.into(),
                evidence: format!("results/synthesis/{vendor}.md"),
                nextpnr: String::new(),
                die: String::new(),
                packages: vec![],
                timing_source: String::new(),
                blocked_on: String::new(),
                speed: String::new(),
                tried: String::new(),
            };
            if let Some(tool) = vendor::Backend::for_device(&row) {
                row.status = "external".into();
                row.build = "vendor".into();
                row.evidence = tool.evidence().into();
                row.limits = format!(
                    "{} via 'fpgaflow bitstream'. {} No routed equivalence or hardware validation.",
                    tool.name(),
                    tool.scope()
                );
            }
            rows.push(row);
        }
    }
    Ok(())
}

/// Use the standard family mapping, independent of router availability,
/// selected package and build-specific optimizations.
pub fn mapper(d: &DeviceRow) -> Option<String> {
    if d.status == "blocked" {
        return None;
    }
    let key = d.yfam.as_str();
    Some(match d.flow.as_str() {
        "synth" => return family_pass(key),
        "ice40" => {
            let options = match d.nextpnr_name() {
                s if s.starts_with("hx") => "hx",
                s if s.starts_with("lp") || s.starts_with("lm") => "lp",
                "up5k" => "u -dsp",
                _ => "u",
            };
            format!("synth_ice40 -device {options}")
        }
        "ecp5" => "synth_ecp5".into(),
        "machxo2" | "nexus" if matches!(key, "xo2" | "xo3" | "xo3d" | "lifcl" | "lfd2nx") => {
            format!("synth_lattice -family {key}")
        }
        "gowin" if matches!(key, "gw1n" | "gw2a" | "gw5a") => format!("synth_gowin -family {key}"),
        "cyclonev" => "synth_intel_alm -family cyclonev".into(),
        "gatemate" => "synth_gatemate -luttree".into(),
        flow if crate::core::is_series7(flow) => "synth_xilinx -family xc7".into(),
        _ => return None,
    })
}

#[derive(Debug, serde::Serialize)]
pub struct Report {
    #[serde(skip)]
    pub dir: PathBuf,
    pub device: String,
    pub target: String,
    pub family: String,
    pub mapper: String,
    pub top: String,
    pub top_cells: BTreeMap<String, usize>,
    pub elapsed_s: f64,
    pub limits: &'static str,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub notes: Vec<String>,
}

impl Report {
    pub fn export(&self, out: &Path) -> std::io::Result<()> {
        fs::create_dir_all(out)?;
        if fs::read_dir(out)?.next().is_some() {
            return Err(std::io::Error::other(
                "choose a new or empty output directory",
            ));
        }
        for name in ["synth.log", "synth.json", "synthesis.json"] {
            let mut src = fs::File::open(self.dir.join(name))?;
            let mut dst = fs::File::create_new(out.join(name))?;
            std::io::copy(&mut src, &mut dst)?;
        }
        Ok(())
    }
}

#[derive(Debug)]
pub struct Error(pub i32, pub String);

impl From<String> for Error {
    fn from(msg: String) -> Self {
        Self(EXIT_REFUSED, msg)
    }
}

impl From<std::io::Error> for Error {
    fn from(err: std::io::Error) -> Self {
        Self(EXIT_BUILD_FAILED, err.to_string())
    }
}

impl From<Stop> for Error {
    fn from(stop: Stop) -> Self {
        match stop {
            Stop::Cancelled => Self(EXIT_CANCELLED, "Synthesis cancelled".into()),
            Stop::Refused(msg) => Self(EXIT_REFUSED, msg),
            Stop::BuildFailed(_, msg) => Self(EXIT_BUILD_FAILED, msg),
        }
    }
}

/// The CLI and Studio share source staging, VHDL conversion, cancellation,
/// tool discovery and netlist format with the full implementation flow.
pub fn run(
    tc: &NativeToolchain,
    devices: &[DeviceRow],
    req: &BuildRequest,
    cancel: &AtomicBool,
) -> Result<Report, Error> {
    let start = Instant::now();
    let cfg = req
        .design_dir
        .as_ref()
        .map(|d| crate::core::parse_cfg(&d.join("design.cfg")))
        .unwrap_or_default();
    let setting = |value: &str, key: &str| {
        if value.trim().is_empty() {
            cfg.get(key).cloned().unwrap_or_default()
        } else {
            value.trim().to_string()
        }
    };
    let given = setting(&req.device, "DEVICE");
    let (dev, rest) = resolve_device(devices, &given)?;
    let pass = mapper(dev).ok_or_else(|| format!("No synthesis mapper for {}", dev.device))?;
    if !rest.is_empty() {
        resolve_part(dev, &rest, &given, "", "", None)?;
    }
    let mut top = setting(&req.top, "TOP");
    if !top.is_empty() && !valid_identifier(&top) {
        return Err(format!("Invalid top name '{top}'").into());
    }
    let exe = tc
        .synth
        .as_ref()
        .ok_or_else(|| "Install Yosys or fpgaflow-synth".to_string())?;
    if cancel.load(Ordering::Relaxed) {
        return Err(Stop::Cancelled.into());
    }
    let dir = new_run_dir("synth")?;
    let src = dir.join("src");
    fs::create_dir(&src)?;
    let mut files = gather_sources(req, &cfg, &src, &mut reuse::Staging::default())?;
    if files.hdl_v.is_empty() && files.hdl_vhd.is_empty() {
        return Err("No HDL sources found".to_string().into());
    }
    let mut seen = HashSet::new();
    for path in files.hdl_v.iter().chain(&files.hdl_vhd) {
        let name = path.strip_prefix(&src).unwrap_or(path).to_string_lossy();
        if safe_rel_path(&name).is_none() || !seen.insert(name.to_ascii_lowercase()) {
            return Err(format!("Invalid or duplicate HDL source name '{name}'").into());
        }
    }
    if let Some(dd) = &req.design_dir {
        copy_data_files(dd, &[&dir, &src]);
    }
    let (tx, rx) = mpsc::channel();
    let ctx = Ctx {
        tx: &tx,
        repaint: &|| {},
        cancel,
    };
    if !files.hdl_vhd.is_empty() {
        if src.join("ghdl_synth.v").exists() {
            return Err("Rename ghdl_synth.v before converting VHDL"
                .to_string()
                .into());
        }
        let Some(v) = convert_vhdl(tc, &ctx, &files.hdl_vhd, &src, &mut top)? else {
            let log = rx
                .try_iter()
                .filter_map(|ev| {
                    if let BuildEvent::Log(line) = ev {
                        Some(line)
                    } else {
                        None
                    }
                })
                .collect::<Vec<_>>()
                .join("\n");
            return Err(Error(
                EXIT_BUILD_FAILED,
                format!("GHDL synthesis failed\n{log}"),
            ));
        };
        files.hdl_v.push(v);
    }
    let read = read_verilog_command(&dir, &files.hdl_v);
    let (hier, flag) = if top.is_empty() {
        ("hierarchy -auto-top".into(), String::new())
    } else {
        (format!("hierarchy -top {top}"), format!(" -top {top}"))
    };
    let tristate = tristate::prepare(tc, exe, &ctx, &dir, &files.hdl_v, &read, &hier, &pass)?;
    let read = tristate.read.unwrap_or(read);
    let script = format!("{read}; {hier}; {pass}{flag}; check -assert; {WRITE_SYNTH_NETLIST}");
    let mut cmd = objective::synthesis_command(tc, exe, &dir);
    cmd.args(["-p", &script]);
    let mut result = ctx.run(cmd, None)?;
    // This mapper leaves an enabled pad behind each tri-state buffer. A build repairs it in the same way.
    let remap = |script: &str| cyclonev::pad::remap(&dir.join("synth.json"), script, true);
    if let Some((script, _)) = (result.success() && pass.starts_with("synth_intel_alm")).then(|| remap(&script)).flatten() {
        let mut cmd = objective::synthesis_command(tc, exe, &dir);
        cmd.args(["-p", &script]);
        result = ctx.run(cmd, None)?;
    }
    let log = dir.join("synth.log");
    fs::write(&log, &result.output)?;
    if !result.success() {
        let errors = error_lines(&result.output, 6).join("\n");
        return Err(Error(
            EXIT_BUILD_FAILED,
            format!(
                "Synthesis failed ({:?}). See {}\n{errors}",
                result.end,
                log.display()
            ),
        ));
    }
    let netlist = read_netlist(&dir.join("synth.json")).map_err(|e| Error(EXIT_BUILD_FAILED, e))?;
    let name = synth_interface(Some(&netlist), &top, &dev.flow, &dev.device).top;
    let cells = netlist["modules"][&name]["cells"]
        .as_object()
        .filter(|_| !name.is_empty() && (top.is_empty() || top == name))
        .ok_or_else(|| Error(EXIT_BUILD_FAILED, "Missing synthesized top module".into()))?;
    let mut counts = BTreeMap::new();
    for cell in cells.values() {
        let kind = cell["type"]
            .as_str()
            .ok_or_else(|| Error(EXIT_BUILD_FAILED, "Missing cell type".into()))?;
        *counts.entry(kind.to_string()).or_default() += 1;
    }
    let report = Report {
        dir,
        device: dev.device.clone(),
        target: given,
        family: dev.family.clone(),
        mapper: pass,
        top: name,
        top_cells: counts,
        elapsed_s: start.elapsed().as_secs_f64(),
        limits: LIMITS,
        notes: tristate.notes,
    };
    fs::write(
        report.dir.join("synthesis.json"),
        serde_json::to_vec_pretty(&report).map_err(std::io::Error::other)?,
    )?;
    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalogs_resolve_without_routing_or_programming() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let rows = crate::core::read_devices_checked(root).unwrap();
        let mut passes = HashSet::new();
        for row in rows.iter().filter(|d| d.flow == "synth") {
            let external = vendor::Backend::for_device(row).is_some();
            assert_eq!(row.status, if external { "external" } else { "synth-only" });
            assert_eq!(row.build, if external { "vendor" } else { "no" });
            assert!(row.packages.is_empty());
            for flag in [&row.timer, &row.check, &row.formal] {
                assert_eq!(flag, "no");
            }
            passes.insert(mapper(row).unwrap());
            assert!(resolve_part(row, "", &row.device, "", "", None).is_err());
            for target in std::iter::once(&row.device).chain(&row.aliases) {
                let (found, suffix) = resolve_device(&rows, &target.to_ascii_lowercase()).unwrap();
                assert_eq!(found.device, row.device);
                assert!(suffix.is_empty());
            }
        }
        assert_eq!(passes.len(), 34);
        assert_eq!(
            resolve_device(&rows, "LFD2NX-17").unwrap().0.status,
            "external"
        );
        assert_eq!(resolve_device(&rows, "LFD2NX-40").unwrap().0.flow, "nexus");
        for name in [
            "XCSU50P",
            "XCSU55P",
            "XC6SLX9-unknown",
            "EP4CE22F17C6X",
            "5CEBA4F23C8X",
        ] {
            assert!(resolve_device(&rows, name).is_err(), "{name}");
        }
        for name in ["XCSU45P", "XCSU60P", "XCK26-SFVC784-2LV", "XCK24"] {
            assert_eq!(
                mapper(resolve_device(&rows, name).unwrap().0).unwrap(),
                "synth_xilinx -family xcup"
            );
        }
        assert!(family_pass("xc7; other").is_none());
        assert!(mapper(resolve_device(&rows, "LCMXO256").unwrap().0).is_none());
        assert!(crate::workspace::tools_for_flow("synth").is_empty());
    }
}
