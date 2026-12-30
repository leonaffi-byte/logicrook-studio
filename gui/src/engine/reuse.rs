// SPDX-License-Identifier: MPL-2.0
//! Reuse only a complete, verified native run. A hit materializes independent
//! files in the new run directory. Normal run pruning also bounds the cache.
use super::*;
use crate::chipdb;
use serde::{Deserialize, Serialize};
use std::fmt::Write;

const FILES: &[&str] = &[
    "design.bin",
    "design.bit",
    "design.fs",
    "design.rbf",
    "design.asc",
    "design.config",
    "design.fasm",
    "design.jed",
    "design.txt",
    "design.routed.json",
    "design.route.rbf",
    "best.log",
    "synth.log",
    "pack.log",
    "timing.txt",
    "check.log",
    "check_stable.log",
    "formal.log",
    "post_pnr_v.log",
    "gowin_sp9.v",
    "gowin_iobuf.v",
    "gatemate_pll.v",
    "artix7_ram.v",
    "artix7_clock.v",
    "pins.pcf",
    "pins.lpf",
    "pins.pdc",
    "pins.xdc",
    "pins.cst",
    "pins.ccf",
    "pins.qsf",
    "route.report.json",
    "synth.json",
    "route_input.json",
    "post_pnr.json",
    "post_pnr.v",
    "post_route.json",
    "gate_check.v",
    "check_tb.v",
    "check_trace.v",
    "check_compile.log",
];
// A missing log or netlist should cause a fresh build, even if it went
// missing before the first receipt was written.
const REQUIRED: &[&str] = &[
    "synth.json",
    "best.log",
    "post_pnr.json",
    "post_pnr.v",
    "post_route.json",
    "check.log",
    "formal.log",
];

#[derive(Serialize, Deserialize)]
pub(super) struct Entry {
    key: String,
    synthesis: String,
    plan: Plan,
    winner: u32,
    resources: routing::Resources,
    route_notes: Vec<String>,
    report: BuildReport,
    hashes: BTreeMap<String, String>,
}

pub(super) struct Keys {
    complete: String,
    synthesis: String,
    plan: Plan,
    /// What the report says about the routes, the bitstream and the timing. A build that reuses them repeats it.
    pub(super) route_notes: Vec<String>,
}

#[derive(Clone, Serialize, Deserialize)]
struct Plan {
    // Includes every build input except effort and the number of seeds.
    identity: String,
    // Only useful after fresh synthesis. A match also needs byte-identical
    // synthesis output and effective placement constraints.
    implementation: String,
    flow: String,
    effort: String,
    count: u32,
}

impl Entry {
    // The engine runs seeds 1..=count, ranking by clock speed with a stable
    // seed tie-breaker. A subset containing the same winner cannot select a
    // different bitstream, provided every retained seed ran the same options.
    fn covers(&self, requested: &Plan) -> bool {
        let old = &self.plan;
        if requested.identity != old.identity
            || requested.flow != old.flow
            || self.winner == 0
            || self.winner > requested.count
            || requested.count > old.count
            || self.report.seeds.len() != old.count as usize
        {
            return false;
        }
        let profile = |p: &Plan, seed| {
            routing::Profile::select(&p.flow, seed, p.count, self.resources, &p.effort)
        };
        self.report.seeds.iter().enumerate().all(|(i, row)| {
            row.seed as usize == i + 1
                && row.rc == "0"
                && (row.seed > requested.count
                    || profile(old, row.seed) == profile(requested, row.seed))
        })
    }
}

// Source bytes are hashed. For installed tool binaries, shared libraries and
// chip data (multiple GB), track paths, sizes and high resolution write times.
fn installed(path: &Path, key: &mut String, lanes: usize) -> Option<()> {
    let meta = match fs::metadata(path) {
        Ok(m) => m,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            writeln!(key, "missing {path:?}").ok()?;
            return Some(());
        }
        Err(_) => return None,
    };
    if meta.is_file() {
        writeln!(key, "{path:?} {} {:?}", meta.len(), meta.modified().ok()?).ok()?;
        return Some(());
    }
    if !meta.is_dir() || path.is_symlink() {
        return None;
    }
    installed_dir(path, key, lanes)
}

fn installed_dir(path: &Path, key: &mut String, lanes: usize) -> Option<()> {
    const WIDE: usize = 32;
    let entries = sorted_dir(path)?;
    // A single device database can contain hundreds of tile directories.
    // Split a wide level once and keep each of its subtrees serial.
    let dirs = entries
        .iter()
        .filter(|e| e.file_type().is_ok_and(|t| t.is_dir()));
    if lanes > 1 && entries.len() >= WIDE && dirs.take(WIDE).count() == WIDE {
        for part in map_files_limited(&entries, lanes, |entry| {
            let mut text = String::new();
            installed_entry(entry, &mut text, 1)?;
            Some(text)
        }) {
            key.push_str(&part?);
        }
    } else {
        for entry in &entries {
            installed_entry(entry, key, lanes)?;
        }
    }
    Some(())
}

fn installed_entry(entry: &fs::DirEntry, key: &mut String, lanes: usize) -> Option<()> {
    let m = entry.metadata().ok()?;
    if m.is_file() {
        writeln!(
            key,
            "{:?} {} {:?}",
            entry.path(),
            m.len(),
            m.modified().ok()?
        )
        .ok()?;
    } else if m.is_dir() && !m.file_type().is_symlink() {
        installed_dir(&entry.path(), key, lanes)?;
    } else {
        installed(&entry.path(), key, lanes)?;
    }
    Some(())
}

// Walk independent installation roots concurrently. Commit the fragments
// in the original order, so the cache key is independent of scheduling.
fn append_installation(paths: &[PathBuf], key: &mut String) -> Option<()> {
    // Divide the available threads among roots. Each subtree's budget
    // includes the root worker itself, even if extra threads can't start.
    let cpus = std::thread::available_parallelism().map_or(1, |n| n.get());
    let roots = cpus.min(FILE_WORKERS).min(paths.len()).max(1);
    let lanes = cpus.div_ceil(roots).min(FILE_WORKERS);
    for fragment in map_files_limited(paths, roots, |path| {
        let mut text = String::new();
        installed(path, &mut text, lanes)?;
        Some(text)
    }) {
        key.push_str(&fragment?);
    }
    Some(())
}

fn sorted_dir(dir: &Path) -> Option<Vec<fs::DirEntry>> {
    let mut entries = fs::read_dir(dir)
        .ok()?
        .collect::<std::io::Result<Vec<_>>>()
        .ok()?;
    // DirEntry::file_name allocates an OsString. Avoid repeating it for
    // each comparison when walking large tool or chip database trees.
    entries.sort_by_cached_key(|e| e.file_name());
    Some(entries)
}

// Don't guess dependencies of dynamic file access or external includes.
fn local_dependencies(text: &str) -> bool {
    let lower = text.to_ascii_lowercase();
    if [
        "$fopen",
        "$system",
        "$readmem",
        "$sreadmem",
        "textio",
        "file_open",
        "file of ",
        "__file__",
        "read_sdc ",
        "source ",
        "$value$plusargs",
    ]
    .iter()
    .any(|s| lower.contains(s))
    {
        return false;
    }
    for tail in lower.split("\x60include").skip(1) {
        let Some(name) = tail
            .trim_start()
            .strip_prefix('"')
            .and_then(|s| s.split_once('"'))
            .map(|t| t.0)
        else {
            return false;
        };
        if name.contains(['\\', ':', '\x60']) || safe_rel_path(name).is_none() {
            return false;
        }
    }
    true
}

// A file can refer to a bundled header even through a macro, a relative
// path or a system task. Only skip staging the firmware for plain HDL
// with no such syntax. False positives just keep the full include tree.
fn may_use_firmware(path: &Path, bytes: &[u8]) -> bool {
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    match ext.as_str() {
        "v" | "sv" | "vh" | "svh" | "inc" => bytes.iter().any(|b| matches!(*b, b'`' | b'$' | b'"')),
        "pcf" | "lpf" | "pdc" | "sdc" | "xdc" | "cst" => {
            bytes.contains(&b'$')
                || bytes
                    .windows(3)
                    .any(|s| s[..2].eq_ignore_ascii_case(b"fw") && matches!(s[2], b'/' | b'\\'))
        }
        _ => true,
    }
}

// On Windows, opening a copy again immediately after closing it can stall
// the build. Keep a bounded set of fresh files open through fingerprinting.
// These handles always refer to the staged copies, never the original files.
#[derive(Default)]
pub(super) struct Staging {
    open: HashMap<PathBuf, fs::File>,
}

impl Staging {
    fn create(&self, path: &Path) -> Option<fs::File> {
        if !cfg!(windows) || self.open.len() >= 6 {
            return None;
        }
        let mut options = fs::File::options();
        options.read(true).write(true).create_new(true);
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            // Keep the name bound to this file until it has been hashed.
            const FILE_SHARE_READ: u32 = 1;
            options.share_mode(FILE_SHARE_READ);
        }
        options.open(path).ok()
    }

    pub(super) fn copy(&mut self, from: &Path, path: &Path) -> std::io::Result<()> {
        if cfg!(windows) && self.open.len() < 6 && !is_data_file(&path.to_string_lossy()) {
            let mut source = fs::File::open(from)?;
            let meta = source.metadata()?;
            if meta.is_file() && !meta.permissions().readonly() && meta.len() <= 4 * 1024 * 1024 {
                if let Some(mut dest) = self.create(path) {
                    std::io::copy(&mut source, &mut dest)?;
                    self.open.insert(path.to_owned(), dest);
                    return Ok(());
                }
            }
        }
        // A project can specify two files with the same destination name,
        // including names that differ only in case on Windows.
        self.release_if_present(path);
        fs::copy(from, path).map(|_| ())
    }

    pub(super) fn write(&mut self, path: &Path, data: &[u8]) -> std::io::Result<()> {
        use std::io::Write;
        if data.len() <= 4 * 1024 * 1024 {
            if let Some(mut dest) = self.create(path) {
                dest.write_all(data)?;
                self.open.insert(path.to_owned(), dest);
                return Ok(());
            }
        }
        self.release_if_present(path);
        fs::write(path, data)
    }

    fn release_if_present(&mut self, path: &Path) {
        if !self.open.is_empty() && path.try_exists().unwrap_or(true) {
            self.open.clear();
        }
    }

    fn read(&self, path: &Path) -> std::io::Result<Vec<u8>> {
        use std::io::{Read, Seek};
        let Some(mut f) = self.open.get(path) else {
            return fs::read(path);
        };
        f.rewind()?;
        let mut bytes = Vec::with_capacity(f.metadata()?.len() as usize + 1);
        f.read_to_end(&mut bytes)?;
        Ok(bytes)
    }

    // Closing independent source files can overlap a verified restore.
    // All handles must be closed before returning or launching synthesis.
    pub(super) fn finish<T>(self, work: impl FnOnce() -> T) -> T {
        if self.open.is_empty() {
            return work();
        }
        std::thread::scope(|scope| {
            for file in self.open.into_values() {
                // A failed spawn drops the closure and its file here.
                let _ = std::thread::Builder::new().spawn_scoped(scope, move || drop(file));
            }
            work()
        })
    }
}

#[derive(Default, Debug, PartialEq)]
struct InputKey {
    hdl: String,
    constraints: String,
    may_read_constraints: bool,
    other: String,
}

// Compute the firmware decision from the same staged bytes as the key.
fn inputs(root: &Path, dir: &Path, key: &mut InputKey, staging: &Staging) -> Option<bool> {
    fn visit(dir: &Path, paths: &mut Vec<PathBuf>, small: &mut bool) -> Option<()> {
        for entry in sorted_dir(dir)? {
            let kind = entry.file_type().ok()?;
            if kind.is_dir() {
                visit(&entry.path(), paths, small)?;
            } else if kind.is_file() {
                *small &= entry.metadata().is_ok_and(|m| m.len() <= 4 * 1024 * 1024);
                paths.push(entry.path());
            } else {
                return None;
            }
        }
        Some(())
    }
    let mut paths = Vec::new();
    let mut small = true;
    visit(dir, &mut paths, &mut small)?;
    // Bound peak memory for projects with large firmware images.
    let fingerprint = |p: &PathBuf| {
        let data = staging.read(p).ok()?;
        if !is_data_file(p.to_str()?) && !local_dependencies(std::str::from_utf8(&data).ok()?) {
            return None;
        }
        Some((chipdb::sha256_hex(&data), may_use_firmware(p, &data)))
    };
    let hashes = if small {
        map_files(&paths, fingerprint)
    } else {
        paths.iter().map(fingerprint).collect()
    };
    let mut firmware = false;
    for (p, result) in paths.iter().zip(hashes) {
        let (hash, needed) = result?;
        firmware |= needed;
        let rel = p.strip_prefix(root).ok()?;
        let ext = rel
            .extension()
            .and_then(|s| s.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        let part = match ext.as_str() {
            "v" | "sv" if rel.starts_with("src") => {
                // The firmware scan also detects includes, macros, strings
                // and system tasks that could read a pin file as HDL.
                key.may_read_constraints |= needed;
                &mut key.hdl
            }
            "pcf" | "lpf" | "pdc" | "sdc" | "xdc" | "cst" if rel.starts_with("src") => &mut key.constraints,
            _ => &mut key.other,
        };
        writeln!(part, "{rel:?} {hash}").ok()?;
    }
    Some(firmware)
}

fn stage_inputs(
    root: &Path,
    out: &Path,
    plain_verilog: bool,
    enabled: bool,
    staging: &Staging,
) -> Option<InputKey> {
    let mut key = InputKey::default();
    let source = if enabled {
        inputs(out, &out.join("src"), &mut key, staging)
    } else {
        None
    };
    // Even a non-cacheable design needs its include files for synthesis and
    // simulation. Never return early on a failed or disabled source scan.
    let firmware = out.join("fw");
    let created = fs::create_dir_all(&firmware);
    if !plain_verilog || source != Some(false) {
        if let Ok(rd) = fs::read_dir(root.join("lib").join("fw")) {
            let files = rd
                .flatten()
                .filter(|e| e.path().is_file())
                .collect::<Vec<_>>();
            let copied = map_files(&files, |entry| {
                fs::copy(entry.path(), firmware.join(entry.file_name()))
            });
            if copied.iter().any(Result::is_err) {
                return None;
            }
        }
    }
    source?;
    created.ok()?;
    inputs(out, &firmware, &mut key, staging)?;
    Some(key)
}

fn resolve_python(python: &std::ffi::OsStr) -> Option<PathBuf> {
    let direct = Path::new(python);
    if direct.is_absolute() && direct.is_file() {
        return Some(direct.to_path_buf());
    }
    let path_var = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path_var).filter(|d| d.is_absolute()) {
        let cand = dir.join(python);
        if cand.is_file() {
            return Some(cand);
        }
        #[cfg(windows)]
        {
            let name = python.to_string_lossy();
            if !name.to_ascii_lowercase().ends_with(".exe") {
                let exe = dir.join(format!("{name}.exe"));
                if exe.is_file() {
                    return Some(exe);
                }
            }
        }
    }
    None
}

pub fn installation_key(tc: &NativeToolchain, req: &BuildRequest, dev: &DeviceRow) -> Option<String> {
    let mut k = String::new();
    let mut tools = vec![
        std::env::current_exe().ok()?,
        tc.bin_dir.clone(),
        tc.share_dir.join("yosys"),
        tc.root.join("lib"),
    ];
    if req.root != tc.root {
        tools.push(req.root.join("lib").join("yosys"));
    }
    for path in [&tc.iverilog, &tc.vvp, &tc.ghdl].into_iter().flatten() {
        if !path.starts_with(&tc.bin_dir) {
            tools.push(path.clone());
        }
    }
    writeln!(k, "clocked-check-v3={:?}", std::env::var_os("FPGAFLOW_CHECK_ENGINE")).ok()?;
    if crate::core::is_series7(&dev.flow) {
        let asm_mode = std::env::var("FPGAFLOW_OPENXC7_ASSEMBLER").unwrap_or_else(|_| "auto".into());
        writeln!(k,"xc7-assembler={:?}",std::env::var_os("FPGAFLOW_OPENXC7_ASSEMBLER")).ok()?;
        writeln!(k,"xc7-library-v2={:?}",std::env::var_os("FPGAFLOW_OPENXC7_LIBRARY")).ok()?;
        writeln!(k,"xc7-product-pairs={:?}",std::env::var_os("FPGAFLOW_OPENXC7_PRODUCT_PAIRS")).ok()?;
        writeln!(k,"xc7-mapping-v9={:?}",std::env::var_os("FPGAFLOW_OPENXC7_MAPPING")).ok()?;
        writeln!(k,"xc7-router-v2={:?}",std::env::var_os("FPGAFLOW_OPENXC7_ROUTER")).ok()?;
        let explicit_xc7 = std::env::var_os("FPGAFLOW_OPENXC7").is_some_and(|v| !v.is_empty());
        let die = artix7::die_name(&dev.device)?;
        tools.extend([tc.root.join("xc7-router"), tc.root.join("xc7-library")]);
        if let Some(root) = artix7::root(tc) {
            tools.extend([
                root.join("BUILD-INFO.json"),
                root.join("bin"),
                root.join("lib"),
                root.join("libexec"),
                artix7::fabric_database(&root, &tc.root, &dev.device),
            ]);
            if let Some(extra) = artix7::extension(&tc.root, die) {
                tools.push(tc.root.join(extra).join("build.json"));
                tools.push(tc.root.join(extra).join(format!("chipdb-{die}.bin")));
            } else {
                tools.push(root.join(format!("share/nextpnr/himbaechel/xilinx/chipdb-{die}.bin")));
            }
        } else if explicit_xc7 {
            return None;
        } else {
            writeln!(k, "xc7-root=none").ok()?;
        }
        let python = std::env::var_os("OPENXC7_PYTHON")
            .unwrap_or_else(|| if cfg!(windows) { "python.exe".into() } else { "python3".into() });
        if let Some(interpreter) = resolve_python(&python) {
            tools.push(interpreter);
        } else if asm_mode == "auto" {
            // Native Rust assembler does not require Python on PATH.
            writeln!(k, "xc7-python=none").ok()?;
        } else {
            return None;
        }
    } else if dev.flow == "gowin" {
        writeln!(k, "gw5a-registers-v1={:?}", std::env::var_os("FPGAFLOW_GW5A_OUTPUT_REGISTERS")).ok()?;
        writeln!(k, "gowin-native={:?}", std::env::var_os("FPGAFLOW_GOWIN_NATIVE")).ok()?;
        writeln!(k, "gowin-packer={:?}", std::env::var_os("FPGAFLOW_GOWIN_PACKER")).ok()?;
        writeln!(k, "gowin-root={:?}", std::env::var_os("FPGAFLOW_GOWIN")).ok()?;
        let explicit_gw = std::env::var_os("FPGAFLOW_GOWIN").is_some_and(|v| !v.is_empty());
        tools.extend([
            tc.root.join("gowin.path"),
            tc.root.join("gowin-router"),
            tc.root.join("gowin-area"),
            tc.root.join("gowin-pack"),
        ]);
        if let Some(gw_root) = gowin::root(tc) {
            tools.extend([
                gw_root.join("bin"),
                gw_root.join(format!("share/nextpnr/himbaechel/gowin/chipdb-{}.bin", dev.die)),
            ]);
            // The packer of the suite is a launcher. Its code and data are a Python package.
            let packages: Vec<_> = fs::read_dir(gw_root.join("lib")).into_iter().flatten().flatten()
                .map(|python| python.path().join("site-packages/apycula"))
                .filter(|package| package.is_dir())
                .collect();
            if packages.is_empty() && find_exe(&gw_root.join("bin"), &["gowin_pack"]).is_some() {
                return None;
            }
            tools.extend(packages);
        } else if explicit_gw {
            return None;
        } else {
            writeln!(k, "gowin-resolved=none").ok()?;
        }
        if let Some(dir) = gowin::local_graph_dir(&dev.die) {
            tools.push(tc.root.join(dir));
        }
    } else if dev.flow == "gatemate" {
        writeln!(k, "gatemate-root={:?}", std::env::var_os("FPGAFLOW_GATEMATE")).ok()?;
        writeln!(k, "gowin-root={:?}", std::env::var_os("FPGAFLOW_GOWIN")).ok()?;
        let explicit_gm = std::env::var_os("FPGAFLOW_GATEMATE").is_some_and(|v| !v.is_empty())
            || std::env::var_os("FPGAFLOW_GOWIN").is_some_and(|v| !v.is_empty());
        let db = format!("share/nextpnr/himbaechel/gatemate/chipdb-{}.bin", dev.device);
        if let Some(gm_root) = gatemate::root(tc, &dev.device) {
            writeln!(k, "gatemate-resolved={}", gm_root.display()).ok()?;
            tools.extend([gm_root.join("bin"), gm_root.join(db)]);
        } else if explicit_gm {
            return None;
        } else {
            writeln!(k, "gatemate-resolved=none").ok()?;
        }
    } else if dev.flow == "cyclonev" {
        writeln!(k, "mistral-root={:?}", std::env::var_os("FPGAFLOW_MISTRAL")).ok()?;
        let explicit_cv = std::env::var_os("FPGAFLOW_MISTRAL").is_some_and(|v| !v.is_empty());
        if let Ok(router) = cyclonev::router(&tc.root) {
            tools.push(router);
        } else if explicit_cv {
            return None;
        } else {
            writeln!(k, "mistral-resolved=none").ok()?;
        }
    } else {
        let family = chipdb::Family::from_flow(&dev.flow)?;
        let location = tc.db_location(family)?;
        for entry in family.contents() {
            tools.push(location.share().join(entry));
        }
    }
    append_installation(&tools, &mut k)?;
    Some(k)
}

pub(super) fn prepare(
    tc: &NativeToolchain,
    req: &BuildRequest,
    dev: &DeviceRow,
    cfg: &HashMap<String, String>,
    out: &Path,
    gather: impl FnOnce(&mut Staging) -> Result<Sources, Stop>,
) -> Result<(Sources, Option<Keys>, Staging), Stop> {
    let mut staging = Staging::default();
    let enabled =
        !req.no_check && !req.no_formal && req.scope.is_none() && std::env::var_os("FPGAFLOW_NO_CACHE").is_none();
    // Start scanning the installation before copying project sources. Only
    // the staged bytes are used to decide whether the build is reusable.
    let (src, inputs, installed) = std::thread::scope(|scope| {
        let inspect = || installation_key(tc, req, dev);
        let worker = if enabled {
            std::thread::Builder::new()
                .spawn_scoped(scope, inspect)
                .ok()
        } else {
            None
        };
        let src = gather(&mut staging)?;
        let verilog = src.hdl_vhd.is_empty()
            && src.hdl_v.iter().all(|p| {
                p.extension().and_then(|e| e.to_str()).is_some_and(|ext| {
                    ext.eq_ignore_ascii_case("v") || ext.eq_ignore_ascii_case("sv")
                })
            });
        let inputs = stage_inputs(&req.root, out, verilog, enabled, &staging);
        let installed = match worker {
            Some(w) => w.join().ok().flatten(),
            None if inputs.is_some() => inspect(),
            None => None,
        };
        Ok::<_, Stop>((src, inputs, installed))
    })?;
    let keys = inputs.zip(installed).and_then(|(inputs, installed)| {
        build_keys(tc, req, dev, cfg, out, &src, &inputs, &installed)
    });
    Ok((src, keys, staging))
}

fn build_keys(
    tc: &NativeToolchain,
    req: &BuildRequest,
    dev: &DeviceRow,
    cfg: &HashMap<String, String>,
    out: &Path,
    src: &Sources,
    input_key: &InputKey,
    installed: &str,
) -> Option<Keys> {
    let mut k = format!(
        "verified-v8\n{tc:?}\n{dev:?}\n{:?}\n",
        cfg.iter()
            .filter(|(name, _)| name.as_str() != "FREQ")
            .collect::<BTreeMap<_, _>>()
    );
    writeln!(
        k,
        "{:?} {:?} {:?} {:?} {:?}",
        req.root, req.design_dir, req.device, req.package, req.top
    )
    .ok()?;
    for path in src
        .hdl_v
        .iter()
        .chain(&src.hdl_vhd)
        .chain(src.cons.iter().map(|(_, p)| p))
    {
        writeln!(k, "{:?}", path.strip_prefix(out).ok()?).ok()?;
    }
    // For an objective search the winning netlist depends on the placement
    // budget and clock target. Only an identical search may restore a result.
    if req.objective != crate::core::Objective::Performance {
        writeln!(k, "{}-search-v1 {} {} {}", dev.flow, req.objective.key(), req.effort, req.seeds).ok()?;
    }
    k.push_str(&input_key.other);
    k.push_str(installed);
    for var in [
        "PATH",
        "LD_LIBRARY_PATH",
        "DYLD_LIBRARY_PATH",
        "YOSYS_DATDIR",
        "ABC",
        "GHDL_PREFIX",
        "IVERILOG_ICONFIG",
    ] {
        writeln!(k, "{var} {:?}", std::env::var_os(var)).ok()?;
    }
    let context = chipdb::sha256_hex(k.as_bytes());
    // Studio writes the requested frequency to design.cfg. It affects
    // placement, never the synthesis script. A constraint file is also
    // independent when plain Verilog cannot read it and SRCS does not
    // list it as an input to read_verilog.
    let plain = !input_key.may_read_constraints
        && src.hdl_vhd.is_empty()
        && src.hdl_v.iter().all(|p| {
            p.extension()
                .and_then(|s| s.to_str())
                .is_some_and(|e| e.eq_ignore_ascii_case("v") || e.eq_ignore_ascii_case("sv"))
        });
    let pins = if plain { "" } else { &input_key.constraints };
    let synthesis = chipdb::sha256_hex(format!("{context}\n{}{pins}", input_key.hdl).as_bytes());
    let options = format!(
        "{:?} {} {} {:?} {:?} {:?}\n{}",
        req.freq,
        req.auto_pins,
        req.allow_unconstrained,
        req.route_top,
        req.sim,
        cfg.get("FREQ"),
        input_key.constraints
    );
    let plan_key = format!("{synthesis} {options}");
    let plan = Plan {
        implementation: chipdb::sha256_hex(format!("{context} {options}").as_bytes()),
        identity: chipdb::sha256_hex(plan_key.as_bytes()),
        count: routing::seed_count(&dev.flow, &req.effort, req.seeds),
        flow: dev.flow.clone(),
        effort: req.effort.clone(),
    };
    Some(Keys {
        complete: chipdb::sha256_hex(
            format!("{plan_key} {} {:?}", plan.count, plan.effort).as_bytes(),
        ),
        synthesis,
        plan,
        route_notes: Vec::new(),
    })
}

fn stage_receipt(dir: &Path, entry: &Entry) -> Option<(PathBuf, PathBuf)> {
    let bytes = serde_json::to_vec(entry).ok()?;
    let tmp = dir.join(".verified.tmp");
    fs::write(&tmp, &bytes).ok()?;
    let name = format!(".verified-{}-{}", entry.key, chipdb::sha256_hex(&bytes));
    Some((tmp, dir.join(name)))
}

fn publish(dir: &Path, entry: &Entry) -> Option<()> {
    let (tmp, path) = stage_receipt(dir, entry)?;
    fs::rename(tmp, path).ok()
}

pub(super) fn remember(
    keys: Keys,
    rep: &BuildReport,
    winner: u32,
    resources: routing::Resources,
) -> Option<()> {
    if rep.verdict() != Verdict::Verified
        || rep.sha256.is_empty()
        || winner == 0
        || winner > keys.plan.count
        || rep.seeds.len() != keys.plan.count as usize
        || rep.seeds.iter().any(|s| s.rc != "0")
    {
        return None;
    }
    // Start the largest netlists first. The receipt still records hashes
    // in name order and is ineligible if any artifact cannot be read.
    let mut files = Vec::new();
    for name in FILES {
        let path = rep.out_dir.join(name);
        match fs::metadata(&path) {
            Ok(meta) if meta.is_file() => files.push((meta.len(), name, path)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
            _ => return None,
        }
    }
    files.sort_unstable_by_key(|file| std::cmp::Reverse(file.0));
    let hashes: BTreeMap<_, _> = map_files(&files, |(_, name, path)| {
        Some((name.to_string(), chipdb::sha256_file(path).ok()?))
    })
    .into_iter()
    .collect::<Option<_>>()?;
    if REQUIRED.iter().any(|p| !hashes.contains_key(*p)) {
        return None;
    }
    publish(
        &rep.out_dir,
        &Entry {
            key: keys.complete,
            synthesis: keys.synthesis,
            plan: keys.plan,
            winner,
            resources,
            route_notes: keys.route_notes,
            report: rep.clone(),
            hashes,
        },
    )
}

enum Lookup<'a> {
    Complete(&'a str),
    Covered(&'a Keys),
    Synthesis(&'a Keys),
    Implementation(&'a Keys, &'a Path),
}

fn find(wanted: Lookup<'_>, dir: &Path) -> Option<(PathBuf, Entry)> {
    let prefix = match wanted {
        Lookup::Complete(key) => format!(".verified-{key}-"),
        Lookup::Covered(_) | Lookup::Synthesis(_) | Lookup::Implementation(..) => {
            ".verified-".to_string()
        }
    };
    let mut backend_inputs = None;
    for entry in sorted_dir(dir.parent()?)?.into_iter().rev() {
        if !entry.file_name().to_str()?.starts_with("build_")
            || !entry.file_type().ok()?.is_dir()
            || entry.path() == dir
        {
            continue;
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            if entry.metadata().ok()?.uid() != dir.metadata().ok()?.uid() {
                continue;
            }
        }
        let Ok(files) = fs::read_dir(entry.path()) else {
            continue;
        };
        for file in files.flatten() {
            let name = file.file_name();
            let name = name.to_str()?;
            if !name.starts_with(&prefix) {
                continue;
            }
            let Some((key, hash)) = name.strip_prefix(".verified-")?.rsplit_once('-') else {
                continue;
            };
            if !file.file_type().ok()?.is_file() || file.metadata().ok()?.len() > 4 * 1024 * 1024 {
                continue;
            }
            let bytes = fs::read(file.path()).ok()?;
            if chipdb::sha256_hex(&bytes) != hash {
                continue;
            }
            let Ok(hit) = serde_json::from_slice::<Entry>(&bytes) else {
                continue;
            };
            let matches = match wanted {
                Lookup::Complete(complete) => hit.key == complete,
                Lookup::Covered(keys) => {
                    hit.key != keys.complete
                        && hit.synthesis == keys.synthesis
                        && hit.covers(&keys.plan)
                }
                Lookup::Synthesis(keys) => {
                    hit.key != keys.complete && hit.synthesis == keys.synthesis
                }
                Lookup::Implementation(keys, pins) => {
                    if hit.synthesis == keys.synthesis
                        || hit.plan.implementation != keys.plan.implementation
                        || hit.plan.flow != keys.plan.flow
                        || hit.plan.count != keys.plan.count
                        || hit.plan.effort != keys.plan.effort
                    {
                        continue;
                    }
                    // Avoid reading either file unless there is a candidate,
                    // and hash them only once when several past edits qualify.
                    if backend_inputs.is_none() {
                        backend_inputs = Some((
                            chipdb::sha256_file(&dir.join("synth.json")).ok()?,
                            chipdb::sha256_file(pins).ok()?,
                        ));
                    }
                    let (synth, constraints) = backend_inputs.as_ref()?;
                    hit.hashes.get("synth.json") == Some(synth)
                        && hit.hashes.get(pins.file_name()?.to_str()?) == Some(constraints)
                }
            };
            if matches
                && hit.key == key
                && hit.report.verdict() == Verdict::Verified
                && hit.report.out_dir == entry.path()
            {
                return Some((entry.path(), hit));
            }
        }
    }
    None
}

pub(super) enum Expansion {
    OriginalWinner(Box<BuildReport>),
    NewWinner(Vec<SeedRow>),
    Retry,
}

// Use exactly the same ordering for fresh trials and for a mix of old and new ones.
pub(super) fn rank(a: (u32, Option<f64>), b: (u32, Option<f64>)) -> std::cmp::Ordering {
    a.1.unwrap_or(0.0)
        .partial_cmp(&b.1.unwrap_or(0.0))
        .unwrap_or(std::cmp::Ordering::Equal)
        .then(b.0.cmp(&a.0))
}

impl Entry {
    // Only the winner's files survive a verified restore. A retained runner-up
    // cannot win an expanded search if the original winner is also retained.
    pub(super) fn compatible_trials(
        mut self,
        keys: &Keys,
        pins: &Path,
        resources: routing::Resources,
        independent_timer: bool,
    ) -> Option<Self> {
        // XC7 also needs each seed's JSON timing report to promote a new
        // winning route. Only exact results and synthesis can be reused.
        if crate::core::is_series7(&keys.plan.flow) { return None; }
        let requested = &keys.plan;
        let old = &self.plan;
        if old.identity != requested.identity
            || old.flow != requested.flow
            || old.count >= requested.count
            || self.synthesis != keys.synthesis
            || self.resources != resources
            || !self.covers(old)
            || self.report.selected_seed != Some(self.winner)
            || self.report.timing_source.starts_with("icetime ") != independent_timer
            || self.hashes.get(pins.file_name()?.to_str()?)? != &chipdb::sha256_file(pins).ok()?
        {
            return None;
        }
        let rows = &mut self.report.seeds;
        if !valid_measurements(rows) {
            return None;
        }
        let best = rows
            .iter()
            .max_by(|a, b| rank((a.seed, a.mhz), (b.seed, b.mhz)))?;
        if best.seed != self.winner || best.mhz != Some(self.report.fmax) {
            return None;
        }
        let profile =
            |p: &Plan, seed| routing::Profile::select(&p.flow, seed, p.count, resources, &p.effort);
        rows.retain(|row| profile(old, row.seed) == profile(requested, row.seed));
        rows.iter().any(|s| s.seed == self.winner).then_some(self)
    }

    pub(super) fn retained_ids(&self) -> Vec<u32> {
        self.report.seeds.iter().map(|s| s.seed).collect()
    }

    pub(super) fn merge(
        mut self,
        keys: &Keys,
        new: Vec<SeedRow>,
        dir: &Path,
        started: Instant,
    ) -> Expansion {
        // Missing trials or mixed timers need the complete search, including
        // the raw nextpnr estimates that a verified icetime report omits.
        if new.is_empty() || !valid_measurements(&new) {
            return Expansion::Retry;
        }
        let original = (self.winner, Some(self.report.fmax));
        let new_wins = new.iter().any(|s| rank((s.seed, s.mhz), original).is_gt());
        let retained = self.retained_ids();
        self.report.seeds.extend(new);
        self.report.seeds.sort_unstable_by_key(|s| s.seed);
        if self.report.seeds.len() != keys.plan.count as usize
            || self
                .report
                .seeds
                .iter()
                .enumerate()
                .any(|(i, s)| s.seed as usize != i + 1)
        {
            return Expansion::Retry;
        }
        if new_wins {
            return Expansion::NewWinner(self.report.seeds);
        }
        let old = self.report.out_dir.clone();
        finish_hit(self, &old, keys, dir, started, retained)
            .map(|r| Expansion::OriginalWinner(Box::new(r)))
            .unwrap_or(Expansion::Retry)
    }
}

fn valid_measurements(rows: &[SeedRow]) -> bool {
    rows.iter()
        .all(|row| row.rc == "0" && row.mhz.is_some_and(|f| f.is_finite() && f > 0.0))
}

/// Reuse the result of the back end only after *fresh* synthesis. A Verilog
/// edit inside a translate-off block, for example, can change the simulation
/// without changing a single gate. Do not restore any simulation result.
pub(super) fn restore_implementation(
    keys: &Keys,
    dir: &Path,
    pins: &Path,
    resources: routing::Resources,
) -> Option<BuildReport> {
    let (old, hit) = find(Lookup::Implementation(keys, pins), dir)?;
    if hit.resources != resources
        || hit.report.timing_state != "met"
        || !hit.covers(&hit.plan)
        || hit.report.selected_seed != Some(hit.winner)
        || !valid_measurements(&hit.report.seeds)
    {
        return None;
    }
    let best = hit
        .report
        .seeds
        .iter()
        .max_by(|a, b| rank((a.seed, a.mhz), (b.seed, b.mhz)))?;
    if best.seed != hit.winner || best.mhz != Some(hit.report.fmax) {
        return None;
    }
    let mut rep = hit.report;
    let (image, config) = match keys.plan.flow.as_str() {
        "ice40" => ("design.bin", "design.asc"),
        "ecp5" | "machxo2" => ("design.bit", "design.config"),
        "nexus" | "artix7" | "spartan7" | "kintex7" | "zynq7" => ("design.bit", "design.fasm"),
        "gowin" => ("design.fs", "design.routed.json"),
        "gatemate" => ("design.bit", "design.txt"),
        "cyclonev" => ("design.rbf", "design.route.rbf"),
        _ => return None,
    };
    let bit = old.join(image);
    if rep.bitstream.as_ref() != Some(&bit) || hit.hashes.get(image)? != &rep.sha256 {
        return None;
    }
    let new_bit = dir.join(image);
    rep.prog_sram = rep.prog_sram.replace(bit.to_str()?, new_bit.to_str()?);
    rep.prog_flash = rep.prog_flash.replace(bit.to_str()?, new_bit.to_str()?);
    rep.bitstream = Some(new_bit);
    rep.out_dir = dir.to_owned();
    rep.reused = false;
    rep.synthesis_reused = false;
    rep.verification_reused = false;
    rep.implementation_reused = true;
    rep.reused_seeds = rep.seeds.iter().map(|s| s.seed).collect();
    rep.check_state = "not run".into();
    rep.check_line.clear();
    rep.notes = hit.route_notes;

    let mut files = BTreeMap::new();
    for name in [
        image,
        config,
        "best.log",
        "pack.log",
        "post_pnr.json",
        "post_route.json",
        "post_pnr.v",
        "post_pnr_v.log",
        "gate_check.v",
        "formal.log",
    ] {
        files.insert(name.to_owned(), hit.hashes.get(name)?.clone());
    }
    for optional in [
        "route.report.json",
        "gowin_sp9.v",
        "gowin_iobuf.v",
        "gatemate_pll.v",
        "artix7_ram.v",
        "artix7_clock.v",
        "route_input.json",
    ] {
        if let Some(hash) = hit.hashes.get(optional) {
            files.insert(optional.to_owned(), hash.clone());
        }
    }
    if rep.timing_source.starts_with("icetime ") {
        files.insert("timing.txt".into(), hit.hashes.get("timing.txt")?.clone());
    }
    materialize(&old, dir, &files)?;
    Some(rep)
}

pub(super) fn restore_synthesis(keys: &Keys, dir: &Path) -> Option<Entry> {
    let (old, hit) = find(Lookup::Synthesis(keys), dir)?;
    let source = old.join("synth.json");
    let meta = fs::symlink_metadata(&source).ok()?;
    if !meta.is_file() || meta.len() > 256 * 1024 * 1024 {
        return None;
    }
    let bytes = fs::read(source).ok()?;
    if chipdb::sha256_hex(&bytes) != *hit.hashes.get("synth.json")? {
        return None;
    }
    let path = dir.join("synth.json");
    if fs::write(&path, bytes).is_err() {
        let _ = fs::remove_file(path);
        return None;
    }
    Some(hit)
}

const FILE_WORKERS: usize = 6;

// Workers take the next available file as they finish. A large netlist
// cannot hold up the small files that used to share its lane. The caller
// also drains the queue, including when a worker cannot be started.
fn map_files<T: Sync, U: Send>(files: &[T], f: impl Fn(&T) -> U + Sync) -> Vec<U> {
    let lanes = std::thread::available_parallelism().map_or(1, |n| n.get().min(FILE_WORKERS));
    map_files_limited(files, lanes, f)
}

fn map_files_limited<T: Sync, U: Send>(
    files: &[T],
    lanes: usize,
    f: impl Fn(&T) -> U + Sync,
) -> Vec<U> {
    let lanes = lanes.min(files.len());
    if lanes <= 1 {
        return files.iter().map(f).collect();
    }
    let next = std::sync::atomic::AtomicUsize::new(0);
    let work = || {
        let mut results = Vec::new();
        loop {
            let index = next.fetch_add(1, Ordering::Relaxed);
            let Some(file) = files.get(index) else { break };
            results.push((index, f(file)));
        }
        results
    };
    std::thread::scope(|scope| {
        let workers: Vec<_> = (1..lanes)
            .filter_map(|_| std::thread::Builder::new().spawn_scoped(scope, work).ok())
            .collect();
        let mut results = work();
        for worker in workers {
            results.extend(worker.join().expect("file worker panicked"));
        }
        // Preserve compilation order, installation keys and error ordering.
        results.sort_unstable_by_key(|(index, _)| *index);
        results.into_iter().map(|(_, value)| value).collect()
    })
}

fn materialize(old: &Path, dir: &Path, hashes: &BTreeMap<String, String>) -> Option<()> {
    let mut files = Vec::with_capacity(hashes.len());
    let mut size = 0u64;
    for (name, hash) in hashes {
        if !FILES.contains(&name.as_str()) {
            return None;
        }
        let path = old.join(name);
        let meta = fs::symlink_metadata(&path).ok()?;
        size = size.checked_add(meta.len())?;
        if !meta.is_file() || size > 256 * 1024 * 1024 {
            return None;
        }
        files.push((meta.len(), path, dir.join(name), hash));
    }
    // Distribute the largest netlists across different workers. Only write
    // the verified bytes. Copying the source path again could race with edits.
    files.sort_unstable_by_key(|f| std::cmp::Reverse(f.0));
    // Each worker writes its own verified buffer immediately. Large files
    // can finish while other workers read and hash the remaining inputs.
    let writes = map_files(&files, |(len, path, dst, hash)| {
        use std::io::{Read as _, Write as _};
        let mut bytes = Vec::with_capacity(*len as usize + 1);
        fs::File::open(path)
            .ok()?
            .take(len + 1)
            .read_to_end(&mut bytes)
            .ok()?;
        if bytes.len() as u64 != *len || chipdb::sha256_hex(&bytes) != **hash {
            return None;
        }
        let mut dest = fs::File::create_new(dst).ok()?;
        Some(dest.write_all(&bytes).is_ok())
    });
    // None means the destination was never created. Wait for every worker
    // before removing just the new files (including partial writes).
    if writes.iter().any(|s| *s != Some(true)) {
        for ((_, _, path, _), state) in files.iter().zip(writes) {
            if state.is_some() {
                let _ = fs::remove_file(path);
            }
        }
        return None;
    }
    Some(())
}

// Compare live files just before an ordered overwrite. An earlier copy can
// change later destinations through hard links. Timestamps and sizes alone
// cannot tell us that an exported bitstream is still the one we verified.
fn same_output(src: &Path, dst: &Path) -> std::io::Result<bool> {
    use std::io::Read as _;
    let old = fs::symlink_metadata(dst)?;
    if !old.is_file() || old.permissions().readonly() {
        return Ok(false);
    }
    let mut source = fs::File::open(src)?;
    let new = source.metadata()?;
    if !new.is_file() || new.permissions() != old.permissions() || new.len() != old.len() {
        return Ok(false);
    }
    let mut target = fs::File::open(dst)?;
    let mut left = new.len();
    let mut a = [0; 32 * 1024];
    let mut b = [0; 32 * 1024];
    while left > 0 {
        let n = left.min(a.len() as u64) as usize;
        source.read_exact(&mut a[..n])?;
        target.read_exact(&mut b[..n])?;
        if a[..n] != b[..n] {
            return Ok(false);
        }
        left -= n as u64;
    }
    Ok(source.read(&mut a[..1])? == 0 && target.read(&mut b[..1])? == 0)
}

const OUTPUTS: &[&str] = &[
    "design.bin",
    "design.bit",
    "design.fs",
    "design.rbf",
    "design.asc",
    "design.config",
    "design.fasm",
    "design.jed",
    "design.txt",
    "design.routed.json",
    "design.route.rbf",
    "flow.json",
    "pack.log",
    "best.log",
    "synth.log",
    "timing.txt",
    "check.log",
    "check_stable.log",
    "formal.log",
    "pins.pcf",
    "pins.lpf",
    "pins.pdc",
    "pins.xdc",
    "pins.cst",
    "pins.ccf",
    "pins.qsf",
    "route.report.json",
    "synth.json",
    "route_input.json",
    "post_pnr.json",
];

/// Open prior outputs while the engine builds. On Windows the first open
/// after copying a large netlist can take longer than reading all its bytes.
/// Keep no handles or comparison results. Ordered writes can change other
/// names through hard links, so the export still checks each live file.
#[cfg(windows)]
pub fn prepare_existing_export(out: &Path) {
    use std::os::windows::fs::MetadataExt;
    const REPARSE_POINT: u32 = 0x400;
    const OFFLINE: u32 = 0x1000;
    let local = |m: &fs::Metadata| m.file_attributes() & (REPARSE_POINT | OFFLINE) == 0;
    let regular = |file: &Path| {
        fs::symlink_metadata(file).is_ok_and(|m| {
            m.is_file() && local(&m) && !m.permissions().readonly() && m.len() <= 256 * 1024 * 1024
        })
    };
    if !fs::symlink_metadata(out).is_ok_and(|m| m.is_dir() && local(&m))
        || !regular(&out.join("flow.json"))
    {
        return;
    }
    // The largest files (post-route and synthesis JSON) are last in export order.
    let paths: Vec<_> = OUTPUTS.iter().rev().map(|name| out.join(name)).collect();
    map_files(&paths, |path| {
        if regular(path) {
            let _ = fs::File::open(path);
        }
    });
}

/// Copy the user-facing outputs after the build or restore is complete.
/// Preserve sequential overwrite behavior for existing destinations, which
/// could contain links between different output names.
pub fn copy_build_outputs(rep: &BuildReport, out: &Path) -> std::io::Result<usize> {
    fs::create_dir_all(out)?;
    let mut files = Vec::new();
    for &name in OUTPUTS {
        let src = rep.out_dir.join(name);
        if src.is_file() {
            files.push((src, out.join(name)));
        }
    }
    let copy = |(src, dst): &(PathBuf, PathBuf)| fs::copy(src, dst);
    // The CLI may already be logging to a separate file in this directory.
    // Only a destination collision (including a dangling symlink) or a
    // metadata error requires preserving sequential overwrite order.
    let independent = files.iter().all(|(_, dst)| {
        matches!(fs::symlink_metadata(dst), Err(e) if e.kind() == std::io::ErrorKind::NotFound)
    });
    if independent {
        for result in map_files(&files, copy) {
            result?;
        }
    } else {
        // The report is different on every run. Finish the short prefix
        // through flow.json in order, then compare the remaining logs and
        // netlists concurrently. A copy can change another name through a
        // hard link, so only trust matches up to the first changed output.
        let split = files.iter().position(|(src, _)| src.ends_with("flow.json")).map_or(0, |i| i + 1);
        let (prefix, rest) = files.split_at(split);
        let same = |(src, dst): &(PathBuf, PathBuf)| same_output(src, dst).unwrap_or(false);
        for pair in prefix {
            if !same(pair) {
                copy(pair)?;
            }
        }
        let matches = map_files(rest, same);
        if let Some(changed) = matches.iter().position(|&equal| !equal) {
            copy(&rest[changed])?;
            for pair in &rest[changed + 1..] {
                if !same(pair) {
                    copy(pair)?;
                }
            }
        }
    }
    Ok(files.len())
}

pub(super) fn restore(keys: &Keys, dir: &Path, started: Instant) -> Option<BuildReport> {
    let (old, mut hit) =
        find(Lookup::Complete(&keys.complete), dir).or_else(|| find(Lookup::Covered(keys), dir))?;
    if !hit.covers(&keys.plan) {
        return None;
    }
    hit.report.seeds.truncate(keys.plan.count as usize);
    finish_hit(hit, &old, keys, dir, started, Vec::new())
}

fn finish_hit(
    mut hit: Entry,
    old: &Path,
    keys: &Keys,
    dir: &Path,
    started: Instant,
    retained: Vec<u32>,
) -> Option<BuildReport> {
    hit.key.clone_from(&keys.complete);
    hit.plan = keys.plan.clone();
    let rep = &mut hit.report;
    let bit = rep.bitstream.as_deref()?;
    let name = bit.file_name()?.to_str()?;
    if !matches!(name, "design.bin" | "design.bit" | "design.fs" | "design.rbf" | "design.jed")
        || bit != old.join(name)
        || REQUIRED.iter().any(|p| !hit.hashes.contains_key(*p))
        || hit.hashes.get(name)? != &rep.sha256
    {
        return None;
    }
    let new_bit = dir.join(name);
    rep.prog_sram = rep.prog_sram.replace(bit.to_str()?, new_bit.to_str()?);
    rep.prog_flash = rep.prog_flash.replace(bit.to_str()?, new_bit.to_str()?);
    if retained.is_empty() {
        materialize(old, dir, &hit.hashes)?;
    } else {
        // Synthesis, pin generation and the mapping for the router already ran.
        // Preserve their files and hash the current synthesis log before
        // publishing the larger plan.
        let mut copies = hit.hashes.clone();
        copies.remove("synth.log");
        for (name, expected) in &hit.hashes {
            let path = dir.join(name);
            if copies.contains_key(name) && path.is_file() {
                if chipdb::sha256_file(&path).ok()? != *expected {
                    return None;
                }
                copies.remove(name);
            }
        }
        hit.hashes.insert(
            "synth.log".into(),
            chipdb::sha256_file(&dir.join("synth.log")).ok()?,
        );
        materialize(old, dir, &copies)?;
    }
    rep.bitstream = Some(new_bit);
    rep.out_dir = dir.to_owned();
    rep.reused = retained.is_empty();
    rep.synthesis_reused = !rep.reused;
    rep.verification_reused = !rep.reused;
    rep.implementation_reused = false;
    rep.reused_seeds = retained;
    rep.elapsed_s = started.elapsed().as_secs_f64();
    // Both files contain the same completed report. Publish the receipt
    // only after the report is in place so another run cannot see a partial hit.
    std::thread::scope(|scope| {
        let stage = || stage_receipt(dir, &hit);
        let worker = std::thread::Builder::new().spawn_scoped(scope, stage);
        let saved = write_flow_json(&hit.report);
        let receipt = match worker {
            Ok(task) => task.join().ok().flatten(),
            Err(_) => stage(),
        };
        if let Some((tmp, path)) = receipt {
            if saved.is_err() || fs::rename(&tmp, path).is_err() {
                let _ = fs::remove_file(tmp);
            }
        }
    });
    Some(hit.report)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn keys(complete: &str) -> Keys {
        Keys {
            complete: complete.into(),
            synthesis: "same-hdl".into(),
            plan: Plan {
                identity: complete.into(),
                implementation: "same-install".into(),
                flow: "ice40".into(),
                effort: "default".into(),
                count: 1,
            },
            route_notes: Vec::new(),
        }
    }

    fn report(dir: &Path) -> BuildReport {
        let path = dir.join("design.bin");
        fs::write(&path, b"image").unwrap();
        for name in REQUIRED {
            fs::write(dir.join(name), b"trace").unwrap();
        }
        BuildReport {
            seeds: vec![SeedRow {
                seed: 1,
                routing: String::new(),
                rc: "0".into(),
                seconds: 1.0,
                mhz: Some(50.0),
            }],
            out_dir: dir.to_owned(),
            prog_sram: format!("tool {}", path.display()),
            bitstream: Some(path),
            sha256: chipdb::sha256_hex(b"image"),
            build_ok: true,
            check_state: "pass".into(),
            formal_state: "pass".into(),
            timing_state: "met".into(),
            ..Default::default()
        }
    }

    #[test]
    fn smaller_seed_plan_requires_same_winner_profiles_and_inputs() {
        let root = new_run_dir("reuse_test").unwrap();
        let old = root.join("build_1");
        let new = root.join("build_2");
        fs::create_dir(&old).unwrap();
        fs::create_dir(&new).unwrap();
        let mut rep = report(&old);
        rep.seeds = (1..=8)
            .map(|seed| SeedRow {
                seed,
                mhz: Some(if seed == 4 { 50.0 } else { 40.0 }),
                ..rep.seeds[0].clone()
            })
            .collect();
        let mut original = keys("before");
        original.plan.count = 8;
        remember(original, &rep, 4, routing::Resources::Carry).unwrap();
        let mut requested = keys("after");
        requested.plan.count = 4;
        // Different frequency, constraints or other inputs must miss even
        // when synthesis would produce the same netlist.
        assert!(restore(&requested, &new, Instant::now()).is_none());
        requested.plan.identity = "before".into();
        for count in [3, 9] {
            requested.plan.count = count;
            assert!(restore(&requested, &new, Instant::now()).is_none());
        }
        requested.plan.count = 4;
        requested.plan.effort = "fast".into();
        let hit = restore(&requested, &new, Instant::now()).unwrap();
        assert!(hit.reused && !hit.synthesis_reused);
        assert_eq!(
            hit.seeds.iter().map(|s| s.seed).collect::<Vec<_>>(),
            [1, 2, 3, 4]
        );
        assert_eq!(fs::read(new.join("design.bin")).unwrap(), b"image");
        let (_, entry) = find(Lookup::Complete("after"), &old).unwrap();
        assert_eq!(entry.plan.count, 4);
        assert_eq!(entry.winner, 4);
        let _ = fs::remove_dir_all(root);
    }

    fn expansion_fixture(flow: &str, winner: u32) -> (PathBuf, PathBuf, Keys, PathBuf) {
        let root = new_run_dir("expand_test").unwrap();
        let old = root.join("build_1");
        let new = root.join("build_2");
        fs::create_dir(&old).unwrap();
        fs::create_dir(&new).unwrap();
        let mut rep = report(&old);
        rep.selected_seed = Some(winner);
        rep.fmax = 50.0;
        rep.timing_source = if flow == "ice40" {
            "icetime (test)"
        } else {
            "nextpnr-ecp5 static timing analysis"
        }
        .into();
        rep.seeds = (1..=4)
            .map(|seed| SeedRow {
                seed,
                mhz: Some(if seed == winner { 50.0 } else { 40.0 }),
                ..rep.seeds[0].clone()
            })
            .collect();
        let pins = match flow {
            "ice40" => "pins.pcf",
            "gowin" => "pins.cst",
            "gatemate" => "pins.ccf",
            "cyclonev" => "pins.qsf",
            _ => "pins.lpf",
        };
        fs::write(old.join(pins), b"pins").unwrap();
        fs::write(old.join("synth.log"), b"original").unwrap();
        let mut previous = keys("before");
        previous.plan.flow = flow.into();
        previous.plan.count = 4;
        let mut requested = keys("after");
        requested.plan = previous.plan.clone();
        requested.plan.count = 8;
        // A manual eight-seed Normal run changes the third ECP5 profile.
        // The automatic High preset keeps the Normal prefix.
        requested.plan.effort = "default".into();
        remember(previous, &rep, winner, routing::Resources::Logic).unwrap();
        restore_synthesis(&requested, &new).unwrap();
        fs::write(new.join("synth.log"), b"restored").unwrap();
        fs::write(new.join(pins), b"pins").unwrap();
        (root, new.clone(), requested, new.join(pins))
    }

    fn trials(seeds: &[u32], mhz: f64) -> Vec<SeedRow> {
        seeds
            .iter()
            .map(|&seed| SeedRow {
                seed,
                mhz: Some(mhz),
                routing: String::new(),
                rc: "0".into(),
                seconds: 2.0,
            })
            .collect()
    }

    #[test]
    fn expanded_tie_keeps_earlier_seed_and_publishes_independent_receipt() {
        let (root, dir, request, pins) = expansion_fixture("ice40", 2);
        let (_, old) = find(Lookup::Synthesis(&request), &dir).unwrap();
        let entry = old
            .compatible_trials(&request, &pins, routing::Resources::Logic, true)
            .unwrap();
        assert_eq!(entry.retained_ids(), [1, 2, 3, 4]);
        let Expansion::OriginalWinner(rep) =
            entry.merge(&request, trials(&[8, 6, 7, 5], 50.0), &dir, Instant::now())
        else {
            panic!("a tie must keep seed two")
        };
        assert_eq!(rep.selected_seed, Some(2));
        assert!(!rep.reused && rep.synthesis_reused && rep.verification_reused);
        assert_eq!(rep.reused_seeds, [1, 2, 3, 4]);
        assert_eq!(rep.seeds.len(), 8);
        assert_eq!(fs::read(dir.join("synth.log")).unwrap(), b"restored");
        fs::remove_dir_all(root.join("build_1")).unwrap();
        let next = root.join("build_3");
        fs::create_dir(&next).unwrap();
        let again = restore(&request, &next, Instant::now()).unwrap();
        assert!(again.reused && again.reused_seeds.is_empty() && !again.verification_reused);
        assert_eq!(again.seeds.len(), 8);
        assert_eq!(fs::read(next.join("design.bin")).unwrap(), b"image");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn more_seeds_keep_the_old_routes_on_every_flow() {
        for flow in ["ecp5", "gowin", "gatemate", "cyclonev"] {
            let (root, dir, request, pins) = expansion_fixture(flow, 2);
            let (_, old) = find(Lookup::Synthesis(&request), &dir).unwrap();
            let entry = old
                .compatible_trials(&request, &pins, routing::Resources::Logic, false)
                .unwrap();
            let retry: Vec<_> = (1..=8).filter(|seed| !entry.retained_ids().contains(seed)).collect();
            assert!(retry.len() < 8);
            let merged = entry.merge(&request, trials(&retry, 45.0), &dir, Instant::now());
            assert!(matches!(merged, Expansion::OriginalWinner(_)), "{flow}");
            assert_eq!(fs::read(dir.join("design.bin")).unwrap(), b"image");
            let _ = fs::remove_dir_all(root);
        }
    }

    #[test]
    fn expanded_search_retries_changed_profiles_and_ranks_ties_by_id() {
        let (root, dir, request, pins) = expansion_fixture("ecp5", 4);
        let (_, old) = find(Lookup::Synthesis(&request), &dir).unwrap();
        let entry = old
            .compatible_trials(&request, &pins, routing::Resources::Logic, false)
            .unwrap();
        assert_eq!(entry.retained_ids(), [1, 2, 4]);
        let Expansion::NewWinner(rows) = entry.merge(
            &request,
            trials(&[5, 6, 3, 7, 8], 50.0),
            &dir,
            Instant::now(),
        ) else {
            panic!("the rerouted third trial wins a tie")
        };
        assert_eq!(rows[2].seconds, 2.0);
        assert_eq!(rows[3].seconds, 1.0);
        assert!(!dir.join("design.bin").exists());
        let _ = fs::remove_dir_all(root);

        let (root, dir, request, pins) = expansion_fixture("ecp5", 3);
        let (_, old) = find(Lookup::Synthesis(&request), &dir).unwrap();
        assert!(old
            .compatible_trials(&request, &pins, routing::Resources::Logic, false)
            .is_none());
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn reject_mixed_timing_inputs_and_damaged_winner_on_expansion() {
        let (root, dir, mut request, pins) = expansion_fixture("ice40", 1);
        let previous = || find(Lookup::Complete("before"), &dir).unwrap().1;
        let logic = routing::Resources::Logic;
        assert!(previous()
            .compatible_trials(&request, &pins, logic, false)
            .is_none());
        assert!(previous()
            .compatible_trials(&request, &pins, routing::Resources::Carry, true)
            .is_none());
        let original = request.plan.identity.clone();
        request.plan.identity = "other-target".into();
        assert!(previous()
            .compatible_trials(&request, &pins, logic, true)
            .is_none());
        request.plan.identity = original;
        let merge = |rows| {
            previous()
                .compatible_trials(&request, &pins, logic, true)
                .unwrap()
                .merge(&request, rows, &dir, Instant::now())
        };
        for rows in [
            trials(&[5, 6, 7], 45.0),
            trials(&[5, 6, 6, 8], 45.0),
            trials(&[5, 6, 7, 8], 0.0),
        ] {
            assert!(matches!(merge(rows), Expansion::Retry));
        }
        let mut missing = trials(&[5, 6, 7, 8], 45.0);
        missing[2].mhz = None;
        assert!(matches!(merge(missing), Expansion::Retry));
        fs::write(root.join("build_1/design.bin"), b"corrupt").unwrap();
        assert!(matches!(
            merge(trials(&[5, 6, 7, 8], 45.0)),
            Expansion::Retry
        ));
        assert!(!dir.join("formal.log").exists());
        assert!(!dir.join("design.bin").exists());
        fs::write(&pins, b"moved").unwrap();
        assert!(previous()
            .compatible_trials(&request, &pins, logic, true)
            .is_none());
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn reject_changed_profiles_even_if_the_winning_seed_is_still_included() {
        let root = new_run_dir("reuse_test").unwrap();
        let mut rep = report(&root);
        rep.seeds = (1..=4)
            .map(|seed| SeedRow {
                seed,
                ..rep.seeds[0].clone()
            })
            .collect();
        let mut plan = keys("original").plan;
        plan.count = 4;
        plan.flow = "ecp5".into();
        let mut entry = Entry {
            key: "key".into(),
            synthesis: "synth".into(),
            plan: plan.clone(),
            winner: 1,
            resources: routing::Resources::Logic,
            route_notes: Vec::new(),
            report: rep,
            hashes: BTreeMap::new(),
        };
        assert!(entry.covers(&plan));
        plan.count = 3; // Seed 3 changes temperature.
        assert!(!entry.covers(&plan));
        plan.count = 2;
        assert!(entry.covers(&plan));
        plan.count = 1; // Single-seed placement uses the standard settings.
        assert!(!entry.covers(&plan));
        plan.count = 4;
        plan.effort = "high".into();
        entry.resources = routing::Resources::Multiplier;
        assert!(!entry.covers(&plan));
        entry.report.seeds[1].seed = 3;
        assert!(!entry.covers(&entry.plan));
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn parallel_jobs_preserve_source_order_and_cover_every_slot() {
        for n in 0..24 {
            let files = (0..n).collect::<Vec<_>>();
            let results = map_files(&files, |value| value * 2);
            assert_eq!(results, (0..n).map(|v| v * 2).collect::<Vec<_>>());
        }
    }

    #[test]
    fn failed_parallel_restore_keeps_unrelated_data() {
        let root = new_run_dir("reuse_test").unwrap();
        let dir = root.join("build_1");
        let fresh = root.join("build_2");
        fs::create_dir(&dir).unwrap();
        fs::create_dir(&fresh).unwrap();
        let rep = report(&dir);
        remember(keys("match"), &rep, 1, routing::Resources::Logic).unwrap();
        let existing = fresh.join("post_pnr.v");
        fs::write(&existing, b"keep me").unwrap();
        assert!(restore(&keys("match"), &fresh, Instant::now()).is_none());
        assert_eq!(fs::read_dir(&fresh).unwrap().count(), 1);
        assert_eq!(fs::read(existing).unwrap(), b"keep me");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn concurrent_installation_key_matches_serial_with_missing_roots() {
        let dir = new_run_dir("reuse_test").unwrap();
        let nested = dir.join("lib").join("models");
        fs::create_dir_all(&nested).unwrap();
        let paths = [dir.join("lib"), dir.join("missing"), dir.join("driver")];
        fs::write(&paths[2], b"exe").unwrap();
        for name in ["z", "a", "x", "c"] {
            fs::write(nested.join(name), b"cell").unwrap();
        }
        let mut serial = String::new();
        for path in &paths {
            installed(path, &mut serial, 1).unwrap();
        }
        let mut actual = String::new();
        append_installation(&paths, &mut actual).unwrap();
        assert_eq!(actual, serial);
        fs::write(nested.join("a"), b"changed").unwrap();
        let mut modified = String::new();
        append_installation(&paths, &mut modified).unwrap();
        assert_ne!(modified, serial);
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn wide_installation_preserves_file_order_and_detects_deep_changes() {
        let root = new_run_dir("reuse_test").unwrap();
        let tiles = root.join("device").join("tiles");
        for i in (0..40).rev() {
            let dir = tiles.join(format!("tile_{i:02}")).join("bits");
            fs::create_dir_all(&dir).unwrap();
            fs::write(dir.join("tile.db"), [i]).unwrap();
        }
        fs::write(tiles.join("tile_23.notes"), b"metadata").unwrap();
        let key = |lanes| {
            let mut text = String::new();
            installed(&root, &mut text, lanes).unwrap();
            text
        };
        let first = key(1);
        assert_eq!(first.lines().count(), 41);
        assert_eq!(key(4), first);
        let changed = tiles.join("tile_23").join("bits").join("tile.db");
        fs::write(&changed, b"revised").unwrap();
        let second = key(4);
        assert_ne!(second, first);
        assert_eq!(second, key(1));
        fs::remove_file(&changed).unwrap();
        assert_ne!(key(4), second);
        assert_eq!(key(4), key(1));
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn export_skips_equal_files_but_repairs_same_size_edits() {
        let root = new_run_dir("reuse_test").unwrap();
        let rep = report(&root);
        let out = root.join("export");
        let data = vec![5; 2 * 32 * 1024 + 1];
        fs::write(root.join("synth.json"), &data).unwrap();
        fs::write(root.join("flow.json"), b"initial").unwrap();
        let count = copy_build_outputs(&rep, &out).unwrap();
        let unchanged = out.join("design.bin");
        let edited = out.join("synth.json");
        let stamp = std::time::UNIX_EPOCH + Duration::from_secs(1_650_000_000);
        let mark = |path: &Path| {
            fs::OpenOptions::new()
                .write(true)
                .open(path)
                .unwrap()
                .set_modified(stamp)
                .unwrap();
        };
        mark(&unchanged);
        #[cfg(windows)]
        prepare_existing_export(&out);
        // A same-length edit after preparation still has to be repaired.
        let mut damaged = data.clone();
        *damaged.last_mut().unwrap() ^= 1;
        fs::write(&edited, damaged).unwrap();
        mark(&edited);
        mark(&root.join("synth.json"));
        fs::write(root.join("flow.json"), b"updated").unwrap();
        assert_eq!(copy_build_outputs(&rep, &out).unwrap(), count);
        assert_eq!(fs::metadata(unchanged).unwrap().modified().unwrap(), stamp);
        assert_eq!(fs::read(edited).unwrap(), data);
        assert_eq!(fs::read(out.join("flow.json")).unwrap(), b"updated");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn damaged_file_rolls_back_other_verified_writes() {
        let root = new_run_dir("reuse_test").unwrap();
        let old = root.join("build_1");
        let fresh = root.join("build_2");
        fs::create_dir(&old).unwrap();
        fs::create_dir(&fresh).unwrap();
        let rep = report(&old);
        remember(keys("match"), &rep, 1, routing::Resources::Logic).unwrap();
        let keep = fresh.join("keep.txt");
        fs::write(&keep, b"unrelated").unwrap();
        fs::write(old.join("check.log"), b"wrong").unwrap();
        assert!(restore(&keys("match"), &fresh, Instant::now()).is_none());
        assert_eq!(fs::read_dir(&fresh).unwrap().count(), 1);
        assert_eq!(fs::read(keep).unwrap(), b"unrelated");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn export_preserves_open_logs_and_orders_existing_aliases() {
        let root = new_run_dir("reuse_test").unwrap();
        let rep = report(&root);
        let out = root.join("export");
        fs::create_dir(&out).unwrap();
        let log = out.join("build.log");
        fs::write(&log, b"running").unwrap();
        let open = fs::File::open(&log).unwrap();
        copy_build_outputs(&rep, &out).unwrap();
        assert_eq!(fs::read(&log).unwrap(), b"running");
        assert_eq!(fs::read(out.join("design.bin")).unwrap(), b"image");
        // Existing names can refer to the same file. The last file in
        // the export list must win even when other files are independent.
        fs::remove_file(out.join("synth.json")).unwrap();
        fs::hard_link(out.join("design.bin"), out.join("synth.json")).unwrap();
        fs::write(root.join("synth.json"), b"latest").unwrap();
        copy_build_outputs(&rep, &out).unwrap();
        assert_eq!(fs::read(out.join("design.bin")).unwrap(), b"latest");
        assert_eq!(fs::read(root.join("design.bin")).unwrap(), b"image");
        // The last destination appears unchanged at the start of this export.
        // Comparing it too early would leave the first copy in both names.
        fs::write(root.join("design.bin"), b"other!").unwrap();
        copy_build_outputs(&rep, &out).unwrap();
        assert_eq!(fs::read(out.join("design.bin")).unwrap(), b"latest");
        drop(open);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn parallel_comparison_rechecks_links_after_the_report_and_after_a_log_changes() {
        let root = new_run_dir("reuse_test").unwrap();
        let rep = report(&root);
        let out = root.join("export");
        fs::write(root.join("flow.json"), b"before").unwrap();
        copy_build_outputs(&rep, &out).unwrap();
        #[cfg(windows)]
        prepare_existing_export(&out);
        for (first, last) in [("flow.json", "best.log"), ("formal.log", "post_pnr.json")] {
            fs::remove_file(out.join(first)).unwrap();
            fs::hard_link(out.join(last), out.join(first)).unwrap();
            fs::write(root.join(first), b"changed").unwrap();
        }
        copy_build_outputs(&rep, &out).unwrap();
        for name in ["flow.json", "best.log", "formal.log", "post_pnr.json"] {
            assert_eq!(fs::read(out.join(name)).unwrap(), b"trace", "{name}");
        }
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn export_is_independent_and_preserves_additional_files_on_overwrite() {
        let root = new_run_dir("reuse_test").unwrap();
        let rep = report(&root);
        let out = root.join("export");
        fs::write(root.join("check_stable.log"), b"supplemental").unwrap();
        let count = copy_build_outputs(&rep, &out).unwrap();
        assert_eq!(count, fs::read_dir(&out).unwrap().count());
        assert_eq!(
            fs::read(out.join("check_stable.log")).unwrap(),
            b"supplemental"
        );
        fs::write(out.join("design.bin"), b"changed").unwrap();
        assert_eq!(fs::read(root.join("design.bin")).unwrap(), b"image");
        fs::write(out.join("notes.txt"), b"saved").unwrap();
        assert_eq!(copy_build_outputs(&rep, &out).unwrap(), count);
        assert_eq!(fs::read(out.join("design.bin")).unwrap(), b"image");
        assert_eq!(fs::read(out.join("notes.txt")).unwrap(), b"saved");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn source_tool_and_failed_simulation_guard_reuse() {
        let root = new_run_dir("reuse_test").unwrap();
        let src = root.join("src");
        fs::create_dir(&src).unwrap();
        let source = src.join("top.v");
        let tool = root.join("yosys.exe");
        let fingerprint = || {
            let mut input = InputKey::default();
            inputs(&root, &src, &mut input, &Staging::default()).unwrap();
            let mut install = String::new();
            installed(&tool, &mut install, 1).unwrap();
            (input.hdl, install)
        };
        fs::write(&source, "module a; endmodule").unwrap();
        fs::write(&tool, b"first").unwrap();
        let first = fingerprint();
        fs::write(&source, "module b; endmodule").unwrap();
        let second = fingerprint();
        assert_ne!(first.0, second.0);
        assert_eq!(first.1, second.1);
        fs::write(&tool, b"second").unwrap();
        assert_ne!(second.1, fingerprint().1);
        let mut failed = report(&root);
        failed.check_state = "fail".into();
        assert!(remember(keys("failed"), &failed, 1, routing::Resources::Logic).is_none());
        assert!(fs::read_dir(&root).unwrap().all(|f| !f.unwrap().file_name().to_string_lossy().starts_with(".verified")));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn restore_checks_every_copy_and_rebases_paths() {
        let root = new_run_dir("reuse_test").unwrap();
        let dir = root.join("build_1");
        let fresh = root.join("build_2");
        fs::create_dir(&dir).unwrap();
        fs::create_dir(&fresh).unwrap();
        let mut rep = report(&dir);
        rep.formal_state = "unproven".into();
        assert!(remember(keys("match"), &rep, 1, routing::Resources::Logic).is_none());
        rep.formal_state = "pass".into();
        fs::remove_file(dir.join("post_pnr.v")).unwrap();
        assert!(remember(keys("match"), &rep, 1, routing::Resources::Logic).is_none());
        fs::write(dir.join("post_pnr.v"), b"trace").unwrap();
        remember(keys("match"), &rep, 1, routing::Resources::Logic).unwrap();
        assert!(restore(&keys("other"), &fresh, Instant::now()).is_none());
        fs::write(dir.join("post_pnr.v"), b"other").unwrap();
        assert!(restore(&keys("match"), &fresh, Instant::now()).is_none());
        assert!(!fresh.join("design.bin").exists());
        fs::write(dir.join("post_pnr.v"), b"trace").unwrap();
        let got = restore(&keys("match"), &fresh, Instant::now()).unwrap();
        assert!(got.reused);
        assert_eq!(got.bitstream, Some(fresh.join("design.bin")));
        assert_eq!(
            got.prog_sram,
            format!("tool {}", fresh.join("design.bin").display())
        );
        assert_eq!(fs::read(fresh.join("post_pnr.v")).unwrap(), b"trace");
        fs::write(fresh.join("design.bin"), b"other").unwrap();
        assert_eq!(fs::read(dir.join("design.bin")).unwrap(), b"image");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn restored_receipt_requires_a_published_report() {
        let root = new_run_dir("reuse_test").unwrap();
        let old = root.join("build_1");
        let complete = root.join("build_2");
        let blocked = root.join("build_3");
        for dir in [&old, &complete, &blocked] {
            fs::create_dir(dir).unwrap();
        }
        remember(keys("match"), &report(&old), 1, routing::Resources::Logic).unwrap();
        let restored = restore(&keys("match"), &complete, Instant::now()).unwrap();
        let (found, receipt) = find(Lookup::Complete("match"), &blocked).unwrap();
        assert_eq!(found, complete);
        let saved: Value =
            serde_json::from_slice(&fs::read(complete.join("flow.json")).unwrap()).unwrap();
        assert_eq!(saved["sha256"], receipt.report.sha256);
        assert_eq!(saved["elapsed_s"], receipt.report.elapsed_s);
        assert_eq!(receipt.report.elapsed_s, restored.elapsed_s);
        assert_eq!(saved["reused"], true);
        assert!(!complete.join(".verified.tmp").exists());

        // Force the report rename to fail. A later lookup may only see
        // one of the previous, complete runs.
        fs::create_dir(blocked.join("flow.json")).unwrap();
        let _ = restore(&keys("match"), &blocked, Instant::now());
        assert!(blocked.join("design.bin").is_file());
        assert!(fs::read_dir(&blocked).unwrap().all(|entry| !entry
            .unwrap()
            .file_name()
            .to_string_lossy()
            .starts_with(".verified")));
        assert_eq!(find(Lookup::Complete("match"), &old).unwrap().0, complete);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn reusing_a_circuit_never_reuses_simulation_after_a_source_edit() {
        let root = new_run_dir("reuse_test").unwrap();
        let original = root.join("build_1");
        let fresh = root.join("build_2");
        fs::create_dir(&original).unwrap();
        fs::create_dir(&fresh).unwrap();
        let mut rep = report(&original);
        rep.fmax = 50.0;
        rep.selected_seed = Some(1);
        rep.check_line = "old simulation".into();
        rep.notes = vec!["old warning".into()];
        rep.timing_source = "icetime (IceStorm timing data)".into();
        for name in [
            "pins.pcf",
            "pack.log",
            "design.asc",
            "post_pnr_v.log",
            "timing.txt",
            "gate_check.v",
            "check_tb.v",
            "check_stable.log",
            "check_compile.log",
        ] {
            fs::write(original.join(name), b"data").unwrap();
        }
        let resources = routing::Resources::Logic;
        remember(keys("original"), &rep, 1, resources).unwrap();
        let pins = fresh.join("pins.pcf");
        let synth = fresh.join("synth.json");
        fs::write(&pins, b"data").unwrap();
        fs::write(&synth, b"trace").unwrap();
        fs::write(fresh.join("synth.log"), b"current").unwrap();
        let restore = |k: &Keys| restore_implementation(k, &fresh, &pins, resources);
        let mut changed = keys("edited");
        assert!(restore(&changed).is_none());
        changed.synthesis = "edited RTL".into();
        changed.plan.implementation = "different tool or options".into();
        assert!(restore(&changed).is_none());
        changed.plan.implementation = "same-install".into();
        changed.plan.count = 2;
        assert!(restore(&changed).is_none());
        changed.plan.count = 1;
        changed.plan.effort = "fast".into();
        assert!(restore(&changed).is_none());
        changed.plan.effort = "default".into();
        fs::write(&pins, b"pins").unwrap();
        assert!(restore(&changed).is_none());
        fs::write(&pins, b"data").unwrap();
        fs::write(&synth, b"other").unwrap();
        assert!(restore(&changed).is_none());
        fs::write(&synth, b"trace").unwrap();
        for name in [
            "gate_check.v",
            "formal.log",
            "post_pnr.json",
            "timing.txt",
            "design.bin",
        ] {
            let file = original.join(name);
            let data = fs::read(&file).unwrap();
            fs::write(&file, vec![0; data.len()]).unwrap();
            assert!(restore(&changed).is_none(), "accepted damaged {name}");
            assert_eq!(fs::read_dir(&fresh).unwrap().count(), 3);
            fs::write(file, data).unwrap();
        }

        let hit = restore(&changed).unwrap();
        assert!(
            hit.implementation_reused
                && !hit.reused
                && !hit.verification_reused
                && !hit.synthesis_reused
        );
        assert_eq!(hit.reused_seeds, [1]);
        assert_eq!(hit.verdict(), Verdict::Unverified);
        assert!(hit.check_line.is_empty() && hit.notes.is_empty());
        assert_eq!(hit.bitstream, Some(fresh.join("design.bin")));
        assert_eq!(fs::read(fresh.join("synth.log")).unwrap(), b"current");
        assert_eq!(fs::read(fresh.join("gate_check.v")).unwrap(), b"data");
        for name in [
            "check_tb.v",
            "check.log",
            "check_stable.log",
            "check_compile.log",
        ] {
            assert!(!fresh.join(name).exists());
        }
        assert!(remember(changed, &hit, 1, resources).is_none());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn settings_change_restores_only_unchanged_synthesis() {
        let root = new_run_dir("reuse_test").unwrap();
        let dir = root.join("build_1");
        let fresh = root.join("build_2");
        fs::create_dir(&dir).unwrap();
        fs::create_dir(&fresh).unwrap();
        remember(keys("old"), &report(&dir), 1, routing::Resources::Logic).unwrap();
        let mut changed = keys("new");
        changed.synthesis = "different-hdl".into();
        assert!(restore_synthesis(&changed, &fresh).is_none());
        assert!(restore_synthesis(&keys("old"), &fresh).is_none());
        restore_synthesis(&keys("new"), &fresh).unwrap();
        assert_eq!(fs::read(fresh.join("synth.json")).unwrap(), b"trace");
        assert_eq!(fs::read_dir(&fresh).unwrap().count(), 1);
        fs::remove_file(fresh.join("synth.json")).unwrap();
        fs::write(dir.join("synth.json"), b"damaged").unwrap();
        assert!(restore_synthesis(&keys("new"), &fresh).is_none());
        assert!(!fresh.join("synth.json").exists());
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn plain_verilog_avoids_unreferenced_firmware_but_includes_track_changes() {
        let root = new_run_dir("reuse_test").unwrap();
        let library = root.join("lib/fw");
        fs::create_dir_all(&library).unwrap();
        let header = library.join("init.vh");
        fs::write(&header, "localparam START=1;").unwrap();
        let stage = |run: &str, module: &str, plain: bool, enabled: bool| {
            let dir = root.join(run);
            let src = dir.join("src");
            fs::create_dir_all(&src).unwrap();
            fs::write(src.join("counter.sv"), module).unwrap();
            fs::write(src.join("pins.lpf"), "LOCATE COMP \"clk\" SITE \"A1\";").unwrap();
            let key = stage_inputs(&root, &dir, plain, enabled, &Staging::default());
            (key, fs::read(dir.join("fw/init.vh")).ok())
        };

        let simple = "module counter; endmodule";
        let included = "module counter;\n\x60include \"init.vh\"\nendmodule";
        let (a, copy) = stage("standalone", simple, true, true);
        assert!(a.is_some() && copy.is_none());
        let (b, copy) = stage("header", included, true, true);
        assert_eq!(copy.unwrap(), fs::read(&header).unwrap());
        fs::write(&header, "localparam START=2;").unwrap();
        assert_eq!(stage("standalone2", simple, true, true).0, a);
        let (c, copy) = stage("header2", included, true, true);
        assert!(b.is_some() && c.is_some() && b != c);
        assert_eq!(copy.unwrap(), fs::read(&header).unwrap());
        assert!(stage("mixed", simple, false, true).1.is_some());
        for (run, module, enabled) in [
            ("off", simple, false),
            ("memory", "initial $readmemh(path, rom);", true),
            ("macro", "\x60include HEADER", true),
        ] {
            let (key, copy) = stage(run, module, true, enabled);
            assert!(key.is_none());
            assert_eq!(copy.unwrap(), fs::read(&header).unwrap());
        }
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn firmware_detection_keeps_ambiguous_sources_and_paths() {
        for (path, data) in [
            ("top.V", "\x60ifdef ROM"),
            ("top.sv", "$display()"),
            ("top.vh", "attribute = \"init.vh\""),
            ("pins.pdc", "load FW/data"),
            ("pins.lpf", "load fw\\data"),
            ("boot.mem", "00"),
            ("top.vhdl", "entity top is"),
            ("custom", "data"),
        ] {
            assert!(may_use_firmware(Path::new(path), data.as_bytes()), "{path}");
        }
    }

    #[test]
    fn staged_inputs_hash_the_copies_and_release_them_on_misses_and_hits() {
        let root = new_run_dir("reuse_test").unwrap();
        let src = root.join("src");
        fs::create_dir(&src).unwrap();
        let original = root.join("external.v");
        let staged = src.join("top.v");
        let pins = src.join("pins.pcf");
        let hash = |files: &Staging| {
            let mut key = InputKey::default();
            assert_eq!(inputs(&root, &src, &mut key, files), Some(false));
            key
        };
        let mut files = Staging::default();
        fs::write(&original, b"module m; endmodule").unwrap();
        files.copy(&original, &staged).unwrap();
        files.write(&pins, b"set_io clk 12\n").unwrap();
        #[cfg(windows)]
        assert_eq!(files.open.len(), 2);
        let first = hash(&files);
        fs::write(&original, b"module n; endmodule").unwrap();
        assert_eq!(hash(&files), first);
        assert_eq!(files.finish(|| Some(7)), Some(7));
        assert_eq!(hash(&Staging::default()), first);
        assert_eq!(fs::read(&staged).unwrap(), b"module m; endmodule");

        fs::remove_file(&staged).unwrap();
        let mut files = Staging::default();
        files.copy(&original, &staged).unwrap();
        let changed = hash(&files);
        assert_ne!(changed.hdl, first.hdl);
        assert_eq!(changed.other, first.other);
        assert!(files.finish(|| None::<()>).is_none());
        assert_eq!(hash(&Staging::default()), changed);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn repeated_destinations_and_large_projects_keep_the_last_staged_bytes() {
        let root = new_run_dir("reuse_test").unwrap();
        let src = root.join("src");
        fs::create_dir(&src).unwrap();
        let mut files = Staging::default();
        let staged = src.join("top.sv");
        files.write(&staged, b"module a; endmodule").unwrap();
        files.write(&staged, b"module b; endmodule").unwrap();
        assert_eq!(files.read(&staged).unwrap(), b"module b; endmodule");
        let other = root.join("other.sv");
        fs::write(&other, b"module c; endmodule").unwrap();
        for n in 0..10 {
            files
                .copy(&other, &src.join(format!("file{n}.sv")))
                .unwrap();
        }
        #[cfg(windows)]
        assert_eq!(files.open.len(), 6);
        let mut key = InputKey::default();
        assert_eq!(inputs(&root, &src, &mut key, &files), Some(false));
        files.finish(|| ());
        let mut from_disk = InputKey::default();
        inputs(&root, &src, &mut from_disk, &Staging::default()).unwrap();
        assert_eq!(key, from_disk);
        assert_eq!(from_disk.hdl.lines().count(), 11);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn staged_overwrites_detect_includes_and_dynamic_dependencies() {
        let root = new_run_dir("reuse_test").unwrap();
        let src = root.join("src");
        fs::create_dir(&src).unwrap();
        let header = root.join("header.sv");
        fs::write(&header, b"\x60include \"defs.svh\"").unwrap();
        let dest = src.join("top.sv");
        let mut files = Staging::default();
        files.copy(&header, &dest).unwrap();
        let scan = |opened: &Staging| inputs(&root, &src, &mut InputKey::default(), opened);
        assert_eq!(scan(&files), Some(true));
        fs::write(&header, b"initial $readmemh(path, rom);").unwrap();
        files.copy(&header, &dest).unwrap();
        assert_eq!(scan(&files), None);
        files.finish(|| ());
        assert_eq!(scan(&Staging::default()), None);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn cache_input_hash_tracks_content_and_names() {
        let root = new_run_dir("reuse_test").unwrap();
        let hash = || {
            let mut k = InputKey::default();
            inputs(&root, &root, &mut k, &Staging::default()).unwrap();
            k
        };
        let file = root.join("top.v");
        fs::write(&file, "module m; endmodule").unwrap();
        let a = hash();
        fs::write(&file, "module n; endmodule").unwrap();
        let b = hash();
        assert_ne!(a, b);
        fs::write(root.join("rom.mem"), "0000").unwrap();
        assert_ne!(b, hash());
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn dependency_checks_decline_external_or_dynamic_reads() {
        assert!(local_dependencies("\x60include \"defs.svh\""));
        assert!(!local_dependencies("\x60include \"../defs.svh\""));
        assert!(!local_dependencies("\x60include FILENAME"));
        assert!(!local_dependencies("initial $readmemh(path, rom);"));
        assert!(!local_dependencies("use std.textio.all;"));
    }

    #[test]
    fn installation_key_supports_gowin_gatemate_cyclonev_and_series7() {
        let root = new_run_dir("reuse_key_flows").unwrap();
        let bin = root.join("toolchain/bin");
        let share = root.join("toolchain/share");
        fs::create_dir_all(&bin).unwrap();
        fs::create_dir_all(share.join("yosys")).unwrap();
        fs::create_dir_all(root.join("lib")).unwrap();
        let tc = NativeToolchain {
            root: root.clone(),
            bin_dir: bin,
            share_dir: share,
            synth: None,
            pnr_ice40: None,
            pnr_ecp5: None,
            pnr_machxo2: None,
            pnr_nexus: None,
            pack_ice40: None,
            time_ice40: None,
            pack_ecp5: None,
            pack_nexus: None,
            iverilog: None,
            vvp: None,
            ghdl: None,
        };
        let req = BuildRequest {
            root: root.clone(),
            ..Default::default()
        };
        let make_dev = |flow: &str, device: &str, die: &str| DeviceRow {
            family: flow.into(),
            device: device.into(),
            aliases: vec![],
            flow: flow.into(),
            nextpnr: String::new(),
            yfam: String::new(),
            die: die.into(),
            packages: vec![],
            status: "checked".into(),
            build: "yes".into(),
            check: "yes".into(),
            formal: "yes".into(),
            timer: "yes".into(),
            timing_source: String::new(),
            limits: String::new(),
            blocked_on: String::new(),
            speed: String::new(),
            tried: String::new(),
            evidence: String::new(),
        };
        // B-1: Gowin, GateMate, Cyclone V, and Artix-7 must all produce a valid cache key.
        for (flow, device, die) in [
            ("gowin", "GW1N-9C", "GW1N-9C"),
            ("gatemate", "CCGM1A1", "CCGM1A1"),
            ("cyclonev", "5CEBA4F23C7", "5CEBA4F23C7"),
            ("artix7", "XC7A35T", "xc7a35t"),
        ] {
            let dev = make_dev(flow, device, die);
            let key = installation_key(&tc, &req, &dev);
            assert!(key.is_some(), "installation_key returned None for flow {flow}");
        }
        // The Gowin packer in the suite starts a Python package.
        let suite = root.join("oss-cad-suite");
        fs::create_dir_all(suite.join("bin")).unwrap();
        for name in ["gowin_pack", "gowin_pack.exe"] {
            fs::write(suite.join("bin").join(name), "launcher").unwrap();
        }
        let gowin = make_dev("gowin", "GW1N-9C", "GW1N-9C");
        assert!(installation_key(&tc, &req, &gowin).is_none());
        let package = suite.join("lib/python3.11/site-packages/apycula");
        fs::create_dir_all(&package).unwrap();
        fs::write(package.join("gowin_pack.py"), "one").unwrap();
        let before = installation_key(&tc, &req, &gowin).unwrap();
        assert_eq!(installation_key(&tc, &req, &gowin).unwrap(), before);
        fs::write(package.join("gowin_pack.py"), "other").unwrap();
        assert_ne!(installation_key(&tc, &req, &gowin).unwrap(), before);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn restore_implementation_supports_gowin_gatemate_and_cyclonev() {
        for (flow, image, config, cons) in [
            ("gowin", "design.fs", "design.routed.json", "pins.cst"),
            ("gatemate", "design.bit", "design.txt", "pins.ccf"),
            ("cyclonev", "design.rbf", "design.route.rbf", "pins.qsf"),
        ] {
            let root = new_run_dir(&format!("reuse_impl_{flow}")).unwrap();
            let original = root.join("build_1");
            let fresh = root.join("build_2");
            fs::create_dir(&original).unwrap();
            fs::create_dir(&fresh).unwrap();
            let mut rep = report(&original);
            rep.fmax = 50.0;
            rep.selected_seed = Some(1);
            rep.bitstream = Some(original.join(image));
            rep.sha256 = chipdb::sha256_hex(b"image");
            fs::write(original.join(image), b"image").unwrap();
            for name in [
                config,
                cons,
                "pack.log",
                "post_pnr_v.log",
                "gate_check.v",
                "route.report.json",
            ] {
                fs::write(original.join(name), b"data").unwrap();
            }
            if flow == "gatemate" {
                fs::write(original.join("gatemate_pll.v"), b"module CC_PLL; endmodule").unwrap();
            }
            let mut orig_keys = keys("original");
            orig_keys.route_notes = vec!["The clock is slower than wanted.".into()];
            orig_keys.plan.flow = flow.into();
            remember(orig_keys, &rep, 1, routing::Resources::Logic).unwrap();
            fs::write(fresh.join(cons), b"data").unwrap();
            fs::write(fresh.join("synth.json"), b"trace").unwrap();
            let mut changed = keys("edited");
            changed.plan.flow = flow.into();
            changed.synthesis = "edited RTL".into();
            let hit = restore_implementation(&changed, &fresh, &fresh.join(cons), routing::Resources::Logic);
            assert!(hit.is_some(), "restore_implementation failed for {flow}");
            let hit = hit.unwrap();
            assert_eq!(hit.bitstream, Some(fresh.join(image)));
            assert_eq!(hit.notes, ["The clock is slower than wanted."]);
            // The check of the routed netlist compiles this model.
            assert_eq!(fresh.join("gatemate_pll.v").is_file(), flow == "gatemate");
            assert!(fresh.join(image).is_file());
            assert!(fresh.join("route.report.json").is_file());
            let _ = fs::remove_dir_all(root);
        }
    }
}
