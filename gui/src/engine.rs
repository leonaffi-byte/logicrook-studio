// SPDX-License-Identifier: MPL-2.0
pub mod artix7;
pub mod gowin;
pub mod lattice_parts;
mod gatemate;
pub use gatemate::root as gatemate_root;
mod cyclonev;
pub use cyclonev::router as cyclonev_router;
pub(crate) use cyclonev::user_pins as cyclonev_pins;
pub(crate) use gatemate::user_pins as gatemate_pins;
mod clocked;
mod distributed_ram;
mod ecp5_ram;
mod hard_blocks;
mod nexus_dsp;
mod nexus_ram;
mod objective;
mod parity;
mod primitives;
mod reuse;
pub use reuse::copy_build_outputs;
#[doc(hidden)]
pub use reuse::installation_key as reuse_installation_key;
#[cfg(windows)]
pub use reuse::prepare_existing_export;
mod routing;
mod scope_build;
mod system_build;
pub mod synthesis;
pub mod vendor;
pub use scope_build::{list_signals, module_ports, simulation_source, Simulation, SIMULATED_BIT};
pub use system_build::{system_simulation, SystemSimulation};
pub use routing::seed_count;
mod transition;
mod tristate;

use crate::core::{
    ArtifactInfo, BuildEvent, BuildProgress, BuildReport, BuildRequest, DeviceRow, DoctorItem, DoctorReport,
    SeedRow, SimEvent, SimMode, SimRequest, Verdict, EXIT_BUILD_FAILED, EXIT_CANCELLED,
    EXIT_REFUSED,
};
use crate::editor::Diagnostic;
use serde_json::Value;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Component, Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{
    atomic::{AtomicBool, AtomicU64, Ordering},
    mpsc::{self, RecvTimeoutError, Sender},
    Arc, Mutex,
};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Debug)]
pub struct NativeToolchain {
    pub root: PathBuf, // toolchain/ directory
    pub bin_dir: PathBuf,
    pub share_dir: PathBuf,
    pub synth: Option<PathBuf>,
    pub pnr_ice40: Option<PathBuf>,
    pub pnr_ecp5: Option<PathBuf>,
    pub pnr_machxo2: Option<PathBuf>,
    pub pnr_nexus: Option<PathBuf>,
    pub pack_ice40: Option<PathBuf>,
    pub time_ice40: Option<PathBuf>,
    pub pack_ecp5: Option<PathBuf>,
    pub pack_nexus: Option<PathBuf>,
    pub iverilog: Option<PathBuf>,
    pub vvp: Option<PathBuf>,
    pub ghdl: Option<PathBuf>,
}

/// `doctor` item name of a family's chip database.
pub fn db_item_name(fam: crate::chipdb::Family) -> String {
    format!("{} database", fam.label())
}

/// True for the `doctor` items that are chip databases (optional one by one).
pub fn is_db_item(name: &str) -> bool {
    crate::chipdb::Family::ALL.iter().any(|f| db_item_name(*f) == name)
}

fn find_exe(bin_dir: &Path, names: &[&str]) -> Option<PathBuf> {
    for &n in names {
        #[cfg(windows)]
        let cand = bin_dir.join(format!("{}.exe", n));
        #[cfg(not(windows))]
        let cand = bin_dir.join(n);
        if cand.is_file() {
            return Some(cand);
        }
    }
    None
}

fn find_in_system_path(name: &str) -> Option<PathBuf> {
    crate::packs::find_in_path(name)
}

/// Returns `lib_dir` only when it contains the flat relocatable GHDL library
/// layout (`<lib_dir>/ieee` and `<lib_dir>/std`), as used by portable
/// MSYS2/Windows and simulator pack installs. System packages such as
/// Debian/Ubuntu place backend libraries in subdirectories like
/// `/usr/lib/ghdl/mcode/` and rely on GHDL's compiled-in prefix instead of
/// `GHDL_PREFIX`.
fn ghdl_prefix_dir(lib_dir: &Path) -> Option<PathBuf> {
    (lib_dir.join("ieee").is_dir() && lib_dir.join("std").is_dir()).then(|| lib_dir.to_path_buf())
}

/// Resolves a portable `GHDL_PREFIX` relative to `exe`, returning `None` when
/// the adjacent `lib/ghdl` does not directly contain both `ieee` and `std`.
pub(crate) fn ghdl_prefix_for_exe(exe: &Path) -> Option<PathBuf> {
    let parent = exe.parent().filter(|p| !p.as_os_str().is_empty())?;
    parent
        .parent()
        .and_then(|root| ghdl_prefix_dir(&root.join("lib").join("ghdl")))
        .or_else(|| ghdl_prefix_dir(&parent.join("lib").join("ghdl")))
}

fn is_ghdl_exe(exe: &Path) -> bool {
    exe.file_stem()
        .and_then(|s| s.to_str())
        .is_some_and(|s| {
            s.eq_ignore_ascii_case("ghdl")
                || s.get(..5).is_some_and(|p| p.eq_ignore_ascii_case("ghdl-"))
        })
}

fn simulator_command(program: &str, exe: &Path) -> Command {
    let mut cmd = Command::new(exe);
    if let Some(parent) = exe.parent().filter(|p| !p.as_os_str().is_empty()) {
        let cur = std::env::var_os("PATH").unwrap_or_default();
        if let Ok(joined) = std::env::join_paths(
            std::iter::once(parent.to_path_buf()).chain(std::env::split_paths(&cur)),
        ) {
            cmd.env("PATH", joined);
        }
    }
    if program == "ghdl" {
        if let Some(ghdl_lib) = ghdl_prefix_for_exe(exe) {
            cmd.env("GHDL_PREFIX", ghdl_lib);
        }
    }
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd
}

/// The interactive panel can run from a source checkout with just the simulators.
/// Keep native bundle setup for packaged tools, without declaring a synthesis
/// backend installed when only Icarus or GHDL is available.
pub fn panel_simulator(tc: Option<&NativeToolchain>, program: &str) -> Option<Command> {
    let bundled = match program {
        "iverilog" => tc.and_then(|t| t.iverilog.as_ref()),
        "vvp" => tc.and_then(|t| t.vvp.as_ref()),
        "ghdl" => tc.and_then(|t| t.ghdl.as_ref()),
        _ => return None,
    };
    if let (Some(tc), Some(path)) = (tc, bundled) {
        return Some(tc.cmd(path));
    }
    let exe = crate::packs::resolve_simulator(program, None)?;
    Some(simulator_command(program, &exe))
}

impl NativeToolchain {
    pub fn detect(repo_root: &Path) -> Option<Self> {
        let mut candidates = Vec::new();
        if let Some(p) = crate::packs::trusted_env_dir_os(std::env::var_os("FPGAFLOW_TOOLCHAIN")) {
            candidates.push(p);
        }
        if let Ok(exe) = std::env::current_exe() {
            if let Some(p) = exe.parent() {
                candidates.push(p.join("toolchain"));
                if let Some(pp) = p.parent() {
                    // macOS .app bundle: Contents/MacOS/fpgaflow-studio -> Contents/Resources/toolchain
                    candidates.push(pp.join("Resources").join("toolchain"));
                    candidates.push(pp.join("toolchain"));
                    if let Some(ppp) = pp.parent() {
                        candidates.push(ppp.join("toolchain"));
                        if let Some(pppp) = ppp.parent() {
                            candidates.push(pppp.join("toolchain"));
                        }
                    }
                }
            }
        }
        candidates.push(repo_root.join("toolchain"));

        for root in candidates {
            let bin_dir = root.join("bin");
            let synth = find_exe(&bin_dir, &["fpgaflow-synth", "yosys"]);
            if synth.is_some() {
                let share_dir = root.join("share");
                let iverilog = crate::packs::resolve_simulator("iverilog", Some(&bin_dir));
                let vvp = crate::packs::resolve_simulator("vvp", Some(&bin_dir));
                let ghdl = crate::packs::resolve_simulator("ghdl", Some(&bin_dir));
                return Some(Self {
                    root: root.clone(),
                    bin_dir: bin_dir.clone(),
                    share_dir,
                    synth,
                    pnr_ice40: find_exe(&bin_dir, &["fpgaflow-pnr-ice40", "nextpnr-ice40"]),
                    pnr_ecp5: find_exe(&bin_dir, &["fpgaflow-pnr-ecp5", "nextpnr-ecp5"]),
                    pnr_machxo2: find_exe(&bin_dir, &["fpgaflow-pnr-machxo2", "nextpnr-machxo2"]),
                    pnr_nexus: find_exe(&bin_dir, &["fpgaflow-pnr-nexus", "nextpnr-nexus"]),
                    pack_ice40: find_exe(&bin_dir, &["fpgaflow-pack-ice40", "icepack"]),
                    time_ice40: find_exe(&bin_dir, &["fpgaflow-time-ice40", "icetime"]),
                    pack_ecp5: find_exe(&bin_dir, &["fpgaflow-pack-ecp5", "ecppack"]),
                    pack_nexus: find_exe(&bin_dir, &["fpgaflow-pack-nexus", "prjoxide"]),
                    iverilog,
                    vvp,
                    ghdl,
                });
            }
        }
        None
    }

    pub fn cmd(&self, exe: &Path) -> Command {
        let mut c = Command::new(exe);
        let cur_path = std::env::var_os("PATH").unwrap_or_default();
        let mut path_entries: Vec<PathBuf> = Vec::new();
        if let Some(parent) = exe.parent().filter(|p| !p.as_os_str().is_empty() && *p != self.bin_dir) {
            path_entries.push(parent.to_path_buf());
        }
        path_entries.push(self.bin_dir.clone());
        path_entries.extend(std::env::split_paths(&cur_path));
        if let Ok(joined) = std::env::join_paths(&path_entries) {
            c.env("PATH", joined);
        }
        #[cfg(target_os = "linux")]
        {
            let lib_dir = self.root.join("lib");
            if lib_dir.is_dir() {
                let cur = std::env::var("LD_LIBRARY_PATH").unwrap_or_default();
                let val = if cur.is_empty() {
                    lib_dir.display().to_string()
                } else {
                    format!("{}:{}", lib_dir.display(), cur)
                };
                c.env("LD_LIBRARY_PATH", val);
            }
        }
        #[cfg(target_os = "macos")]
        {
            let lib_dir = self.root.join("lib");
            if lib_dir.is_dir() {
                let cur = std::env::var("DYLD_LIBRARY_PATH").unwrap_or_default();
                let val = if cur.is_empty() {
                    lib_dir.display().to_string()
                } else {
                    format!("{}:{}", lib_dir.display(), cur)
                };
                c.env("DYLD_LIBRARY_PATH", val);
            }
        }
        if self.synth.as_deref() == Some(exe) {
            // The bundled Yosys writer can omit formatting whitespace.
            // Stock Yosys ignores this setting.
            c.env("FPGAFLOW_COMPACT_JSON", "1");
        }
        let yosys_share = self.share_dir.join("yosys");
        if yosys_share.is_dir() {
            c.env("YOSYS_DATDIR", &yosys_share);
        }
        // nextpnr's chip databases: the bundle's and the installed packs' (patches/nextpnr-common)
        let chipdb_dirs = crate::chipdb::nextpnr_search_path(&self.share_dir);
        if let Ok(v) = std::env::join_paths(&chipdb_dirs) {
            if !chipdb_dirs.is_empty() {
                c.env("NEXTPNR_CHIPDB_PATH", v);
            }
        }
        if self.ghdl.as_deref() == Some(exe) || is_ghdl_exe(exe) {
            let ghdl_lib = ghdl_prefix_for_exe(exe).or_else(|| {
                exe.starts_with(&self.root)
                    .then(|| ghdl_prefix_dir(&self.root.join("lib").join("ghdl")))
                    .flatten()
            });
            if let Some(ghdl_lib) = ghdl_lib {
                c.env("GHDL_PREFIX", &ghdl_lib);
            }
        }
        #[cfg(windows)]
        c.creation_flags(CREATE_NO_WINDOW);
        c
    }

    /// Non-interactive, single-process stages use the pipes set by run_proc.
    /// On Windows a hidden console still starts a console host per worker.
    /// Leave the usual console setup for tools that launch children (ABC,
    /// iverilog, GHDL) and for user-controlled simulation commands.
    pub(crate) fn standalone_cmd(&self, exe: &Path) -> Command {
        #[allow(unused_mut)]
        let mut cmd = self.cmd(exe);
        #[cfg(windows)]
        {
            const DETACHED_PROCESS: u32 = 0x0000_0008;
            cmd.creation_flags(DETACHED_PROCESS);
        }
        cmd
    }

    /// Where a family's device data is (bundled, or an installed pack), if anywhere.
    pub fn db_location(&self, fam: crate::chipdb::Family) -> Option<crate::chipdb::Location> {
        crate::chipdb::locate(Some(&self.share_dir), fam)
    }

    /// Share folder holding the family's data; the bundle's when it is not installed (for messages).
    fn db_share(&self, fams: &[crate::chipdb::Family]) -> PathBuf {
        fams.iter()
            .find_map(|f| self.db_location(*f))
            .map(|l| l.share().to_path_buf())
            .unwrap_or_else(|| self.share_dir.clone())
    }

    /// IceStorm chip databases (chipdb-*.txt).
    pub fn icebox_dir(&self) -> PathBuf {
        self.db_share(&[crate::chipdb::Family::Ice40]).join("icebox")
    }

    /// Project Trellis database (ECP5, MachXO2/3/3D).
    pub fn trellis_db(&self) -> PathBuf {
        use crate::chipdb::Family;
        self.db_share(&[Family::Ecp5, Family::MachXo]).join("trellis").join("database")
    }

    /// Project Trellis database for one build flow (`ecp5` or `machxo2`).
    pub fn trellis_db_for(&self, flow: &str) -> PathBuf {
        use crate::chipdb::Family;
        let first = if flow == "ecp5" { Family::Ecp5 } else { Family::MachXo };
        self.db_share(&[first]).join("trellis").join("database")
    }

    /// Project Oxide database directory holding the LIFCL dies.
    pub fn oxide_lifcl_dir(&self) -> PathBuf {
        let share = self.db_share(&[crate::chipdb::Family::Nexus]);
        let a = share.join("oxide").join("LIFCL");
        if a.is_dir() {
            return a;
        }
        share.join("oxide").join("database").join("LIFCL")
    }

    pub fn pnr_for(&self, flow: &str) -> Option<&PathBuf> {
        match flow {
            "ice40" => self.pnr_ice40.as_ref(),
            "ecp5" => self.pnr_ecp5.as_ref(),
            "machxo2" => self.pnr_machxo2.as_ref(),
            "nexus" => self.pnr_nexus.as_ref(),
            _ => None,
        }
    }

    pub fn doctor(&self) -> DoctorReport {
        let mut items = Vec::new();
        let name_of = |p: &Option<PathBuf>| {
            p.as_ref()
                .and_then(|x| x.file_name())
                .map(|n| n.to_string_lossy().to_string())
        };
        let family = |items: &mut Vec<DoctorItem>, label: &str, parts: &[(&str, &Option<PathBuf>)]| -> bool {
            let missing: Vec<&str> = parts.iter().filter(|(_, p)| p.is_none()).map(|(n, _)| *n).collect();
            let ok = missing.is_empty();
            items.push(DoctorItem {
                name: label.into(),
                detail: if ok {
                    parts
                        .iter()
                        .filter_map(|(_, p)| name_of(p))
                        .collect::<Vec<_>>()
                        .join(", ")
                } else {
                    format!("missing: {}", missing.join(", "))
                },
                ok,
            });
            ok
        };
        let ice_ok = family(
            &mut items,
            "iCE40",
            &[
                ("synthesis", &self.synth),
                ("place & route", &self.pnr_ice40),
                ("bitstream packer", &self.pack_ice40),
                ("timing (icetime)", &self.time_ice40),
            ],
        );
        let ecp_ok = family(
            &mut items,
            "ECP5",
            &[
                ("synthesis", &self.synth),
                ("place & route", &self.pnr_ecp5),
                ("bitstream packer", &self.pack_ecp5),
            ],
        );
        let xo_ok = family(
            &mut items,
            "MachXO2/3/3D",
            &[
                ("synthesis", &self.synth),
                ("place & route", &self.pnr_machxo2),
                ("bitstream packer", &self.pack_ecp5),
            ],
        );
        let nx_ok = family(
            &mut items,
            "Nexus",
            &[
                ("synthesis", &self.synth),
                ("place & route", &self.pnr_nexus),
                ("bitstream packer", &self.pack_nexus),
            ],
        );
        let sim_ok = self.iverilog.is_some() && self.vvp.is_some();
        items.push(DoctorItem {
            name: "Icarus Verilog".into(),
            detail: match (&self.iverilog, &self.vvp) {
                (Some(p), Some(_)) => p.display().to_string(),
                _ => "missing: iverilog and vvp are needed for the simulation check".into(),
            },
            ok: sim_ok,
        });
        items.push(DoctorItem {
            name: "GHDL (VHDL-2008)".into(),
            detail: self
                .ghdl
                .as_ref()
                .map(|p| p.display().to_string())
                .unwrap_or_else(|| "not installed (optional: needed only for VHDL sources)".into()),
            ok: self.ghdl.is_some(),
        });
        // Chip databases come bundled or as packs installed per family: at least one is needed.
        let kit = artix7::status(self);
        let mut any_db = kit.ok;
        items.push(kit);
        let gowin = gowin::Tools::find(self, "GW1N-9C");
        any_db |= gowin.is_ok();
        items.push(DoctorItem {
            name: "Gowin (optional)".into(),
            ok: gowin.is_ok(),
            detail: gowin.map(|tools| {
                let grades = if gowin::installed_router(&self.root, false, true).is_some() {
                    "A grades and untimed builds available"
                } else if gowin::exact_grade_router(&self.root).is_some() {
                    "A grades available, update router for untimed builds"
                } else {
                    "A grades and untimed builds require scripts/build_gowin_router.py"
                };
                let area = if gowin::installed_router(&self.root, true, true).is_some() {
                    "Minimum area available including untimed builds"
                } else if gowin::installed_router(&self.root, true, false).is_some() {
                    "Minimum area available, update area router for untimed builds"
                } else {
                    "Minimum area requires scripts/build_gowin_router.py --area"
                };
                format!("{} ({grades}, {area})", tools.root.display())
            }).unwrap_or_else(|s|s),
        });
        let cv = cyclonev::router(&self.root);
        any_db |= cv.is_ok();
        items.push(DoctorItem {
            name: "Cyclone V (optional)".into(),
            ok: cv.is_ok(),
            detail: cv.map(|path| format!("{} (routed checks need exported pin states)", path.display()))
                .unwrap_or_else(|e| e),
        });
        let gm = gatemate::Tools::find(self, "CCGM1A1");
        any_db |= gm.is_ok();
        items.push(DoctorItem {
            name: "GateMate (optional)".into(),
            ok: gm.is_ok(),
            detail: gm.map(|tools| format!("{} and gmpack ({})", tools.pnr.display(),
                if gatemate::Tools::find(self,"CCGM1A2").is_ok() {"EVB A1, A2"} else {"EVB A1"}))
                .unwrap_or_else(|e| e),
        });
        for fam in crate::chipdb::Family::ALL {
            let loc = self.db_location(fam);
            any_db |= loc.is_some();
            items.push(DoctorItem {
                name: db_item_name(fam),
                detail: match &loc {
                    Some(crate::chipdb::Location::Bundled(p)) => format!("bundled ({})", p.display()),
                    Some(crate::chipdb::Location::Pack(p)) => format!("installed ({})", p.display()),
                    None => format!("not installed: Settings > Chip databases, or `fpgaflow db install {}`", fam.id()),
                },
                ok: loc.is_some(),
            });
        }
        // GHDL and the databases of families not used are optional; the tools are needed for the four families.
        let ok = ice_ok && ecp_ok && xo_ok && nx_ok && sim_ok && any_db;
        DoctorReport { ok, items }
    }
}

// =========================================================================
// Process control: every tool runs through `run_proc`, which honours cancel and timeouts
// =========================================================================

/// How a tool run ended.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ProcEnd {
    Exited(i32),
    Cancelled,
    TimedOut,
    SpawnFailed(String),
}

#[derive(Clone, Debug)]
pub struct ProcOutcome {
    pub end: ProcEnd,
    /// stdout and stderr, line by line in arrival order.
    pub output: String,
}

impl ProcOutcome {
    pub fn code(&self) -> Option<i32> {
        match self.end {
            ProcEnd::Exited(c) => Some(c),
            _ => None,
        }
    }
    pub fn success(&self) -> bool {
        self.end == ProcEnd::Exited(0)
    }
}

#[cfg(unix)]
extern "C" {
    fn geteuid() -> u32;
    fn kill(pid: i32, signal: i32) -> i32;
}
#[cfg(unix)]
const SIGKILL: i32 = 9;

/// Starts a tool. On Unix it leads a process group of its own, so that `kill_process_tree` also ends what it started.
pub fn spawn_tool(cmd: &mut Command) -> std::io::Result<Child> {
    #[cfg(unix)]
    std::os::unix::process::CommandExt::process_group(cmd, 0);
    let child = cmd.spawn()?;
    #[cfg(unix)]
    interrupt::pass_on_to(child.id() as i32);
    Ok(child)
}

/// Ctrl+C in a terminal and a closed terminal only reach the group of this program. This passes them on to the tools.
#[cfg(unix)]
mod interrupt {
    use super::{kill, SIGKILL};
    use std::sync::{
        atomic::{AtomicI32, Ordering::SeqCst},
        Once,
    };

    extern "C" {
        fn raise(signal: i32) -> i32;
        fn signal(signal: i32, action: usize) -> usize;
        fn waitpid(pid: i32, status: *mut i32, options: i32) -> i32;
    }
    const SIG_DFL: usize = 0;
    const SIG_IGN: usize = 1;
    const WNOHANG: i32 = 1;
    /// SIGHUP, SIGINT, SIGQUIT and SIGTERM.
    const ENDING: [i32; 4] = [1, 2, 3, 15];
    static TOOLS: [AtomicI32; 256] = [const { AtomicI32::new(0) }; 256];

    extern "C" fn end(number: i32) {
        for tool in &TOOLS {
            let id = tool.load(SeqCst);
            // SAFETY: a signal handler may call all four functions. An id that is no longer our child is left alone.
            unsafe {
                if id > 0 && waitpid(id, std::ptr::null_mut(), WNOHANG) >= 0 {
                    kill(-id, SIGKILL);
                }
            }
        }
        // SAFETY: as above. This ends the program as if there were no handler.
        unsafe {
            signal(number, SIG_DFL);
            raise(number);
        }
    }

    pub fn pass_on_to(id: i32) {
        static START: Once = Once::new();
        START.call_once(|| {
            for number in ENDING {
                // SAFETY: `end` has the signature of a handler and lives as long as the program.
                unsafe {
                    // Under nohup the signal stays ignored.
                    if signal(number, end as extern "C" fn(i32) as usize) == SIG_IGN {
                        signal(number, SIG_IGN);
                    }
                }
            }
        });
        // The place of a tool that has ended is free again.
        let _ = TOOLS.iter().find(|tool| {
            let old = tool.load(SeqCst);
            // SAFETY: signal 0 only asks whether the process exists.
            (old == 0 || unsafe { kill(old, 0) } != 0) && tool.compare_exchange(old, id, SeqCst, SeqCst).is_ok()
        });
    }
}

/// Stops a child process and every process it started (yosys-abc, vvp, ...), on Unix if `spawn_tool` started it.
pub fn kill_process_tree(child: &mut Child) {
    #[cfg(windows)]
    {
        let mut tk = Command::new("taskkill");
        tk.args(["/T", "/F", "/PID", &child.id().to_string()])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW);
        let _ = tk.status();
    }
    // The id of a child that has ended can belong to another program by now. A child without a group of its own is not
    // the id of any group.
    #[cfg(unix)]
    if matches!(child.try_wait(), Ok(None)) {
        // SAFETY: a plain system call.
        unsafe { kill(-(child.id() as i32), SIGKILL) };
    }
    let _ = child.kill();
}

const MAX_CAPTURE: usize = 16 * 1024 * 1024;

struct CaptureFile(PathBuf);

impl Drop for CaptureFile {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

enum Captured {
    Bytes(Vec<u8>),
    File(CaptureFile),
}

// Keep small binary results in memory. If there is more data, save the
// prefix and stream the rest of this same invocation to its private file.
// Never pass an incomplete transfer to the consumer.
fn capture_output(
    mut stream: impl std::io::Read,
    limit: usize,
    spill_dir: &Path,
) -> std::io::Result<Captured> {
    use std::io::{Read, Write};
    let mut prefix = Vec::new();
    stream.by_ref().take(limit as u64).read_to_end(&mut prefix)?;
    let mut tail = BufReader::new(stream);
    if tail.fill_buf()?.is_empty() {
        return Ok(Captured::Bytes(prefix));
    }
    // A descendant may hold stdout past the process wait cutoff. A late
    // reader must never write into a retry or another worker's output.
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let path = spill_dir.join(format!(".capture-{}-{}.tmp", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
    let handle = fs::File::create_new(&path)?;
    let spill = CaptureFile(path);
    // Close the file before cleanup on write failure, including on Windows.
    let mut file = handle;
    file.write_all(&prefix)?;
    drop(prefix);
    std::io::copy(&mut tail, &mut file)?;
    file.flush()?;
    Ok(Captured::File(spill))
}

enum ToolIo {
    Log,
    File(fs::File),
    // Binary transfers bypass the line-oriented diagnostic buffer. A sender
    // reports success only after a complete read or write.
    Capture { limit: usize, spill_dir: PathBuf, data: Sender<Captured> },
    Feed { bytes: Arc<Vec<u8>>, sent: Sender<()> },
}

/// Runs `cmd` to completion, collecting its output, passing each line to `on_line`. Returns early
/// (killing the process tree) when `cancel` is set or `timeout` passes. Never blocks on the child
/// without polling the cancel flag.
pub fn run_proc(
    cmd: Command,
    cancel: Option<&AtomicBool>,
    timeout: Option<Duration>,
    on_line: &mut dyn FnMut(&str),
) -> ProcOutcome {
    run_proc_inner(cmd, ToolIo::Log, &|| cancel.is_some_and(|c| c.load(Ordering::Relaxed)), timeout, on_line)
}

/// As `run_proc`, but stdout goes to `stdout_file`; only stderr is collected.
pub fn run_proc_stdout_to(
    cmd: Command,
    stdout_file: fs::File,
    cancel: Option<&AtomicBool>,
    timeout: Option<Duration>,
) -> ProcOutcome {
    run_proc_inner(cmd, ToolIo::File(stdout_file), &|| cancel.is_some_and(|c| c.load(Ordering::Relaxed)), timeout, &mut |_| {})
}

fn run_proc_inner(
    mut cmd: Command,
    io: ToolIo,
    cancelled: &dyn Fn() -> bool,
    timeout: Option<Duration>,
    on_line: &mut dyn FnMut(&str),
) -> ProcOutcome {
    let stdin = if matches!(io, ToolIo::Feed { .. }) { Stdio::piped() } else { Stdio::null() };
    cmd.stdin(stdin).stderr(Stdio::piped());
    let io = match io {
        ToolIo::File(f) => {
            cmd.stdout(f);
            ToolIo::Log
        }
        other => {
            cmd.stdout(Stdio::piped());
            other
        }
    };
    let child = match spawn_tool(&mut cmd) {
        Ok(c) => c,
        Err(e) => {
            return ProcOutcome {
                end: ProcEnd::SpawnFailed(e.to_string()),
                output: String::new(),
            }
        }
    };
    collect_child(child, io, cancelled, timeout, on_line)
}

// Shared by ordinary commands and the Gowin packer after the winning
// route is ready. Apply the same output limits, timeout and cancellation.
fn collect_child(
    mut child: Child,
    io: ToolIo,
    cancelled: &dyn Fn() -> bool,
    timeout: Option<Duration>,
    on_line: &mut dyn FnMut(&str),
) -> ProcOutcome {
    let (ltx, lrx) = mpsc::channel::<String>();
    let mut readers = Vec::new();
    // Share the readers' lifetime signal so blocked pipes never prevent
    // cancellation, timeout or the existing inherited-handle cutoff.
    match io {
        ToolIo::Capture { limit, spill_dir, data } => {
            let stdout = child.stdout.take().expect("piped stdout");
            let alive = ltx.clone();
            readers.push(std::thread::spawn(move || {
                if let Ok(result) = capture_output(stdout, limit, &spill_dir) {
                    let _ = data.send(result);
                }
                drop(alive);
            }));
        }
        ToolIo::Feed { bytes, sent } => {
            let mut stdin = child.stdin.take().expect("piped stdin");
            let alive = ltx.clone();
            readers.push(std::thread::spawn(move || {
                use std::io::Write;
                if stdin.write_all(&bytes).is_ok() {
                    let _ = sent.send(());
                }
                drop(alive);
            }));
        }
        _ => {}
    }
    if let Some(so) = child.stdout.take() {
        let t = ltx.clone();
        readers.push(std::thread::spawn(move || pipe_lines(so, t)));
    }
    if let Some(se) = child.stderr.take() {
        let t = ltx.clone();
        readers.push(std::thread::spawn(move || pipe_lines(se, t)));
    }
    drop(ltx);

    let start = Instant::now();
    let mut output = String::new();
    let mut end: Option<ProcEnd> = None;
    let mut ended_at: Option<Instant> = None;
    let mut readers_done = false;
    loop {
        if !readers_done {
            match lrx.recv_timeout(Duration::from_millis(25)) {
                Ok(first) => {
                    // Amortize the process-status syscall during bursts of tool output.
                    // Bound the batch so verbose children still respond to cancellation.
                    for line in std::iter::once(first).chain(lrx.try_iter().take(127)) {
                        on_line(&line);
                        if output.len() < MAX_CAPTURE {
                            output.push_str(&line);
                            output.push('\n');
                        }
                    }
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => readers_done = true,
            }
        } else if end.is_none() {
            std::thread::sleep(Duration::from_millis(2));
        }
        if end.is_none() {
            if cancelled() {
                kill_process_tree(&mut child);
                end = Some(ProcEnd::Cancelled);
            } else if timeout.map(|t| start.elapsed() >= t).unwrap_or(false) {
                kill_process_tree(&mut child);
                end = Some(ProcEnd::TimedOut);
            } else {
                match child.try_wait() {
                    Ok(Some(st)) => end = Some(ProcEnd::Exited(st.code().unwrap_or(-1))),
                    Ok(None) => {}
                    Err(e) => end = Some(ProcEnd::SpawnFailed(e.to_string())),
                }
            }
            if end.is_some() {
                ended_at = Some(Instant::now());
            }
        }
        if let Some(t) = ended_at {
            // A grandchild that inherited the pipes may outlive the child: stop waiting for it.
            if readers_done || t.elapsed() > Duration::from_secs(2) {
                break;
            }
        }
    }
    let _ = child.wait();
    if readers_done {
        for r in readers {
            let _ = r.join();
        }
    }
    ProcOutcome {
        end: end.unwrap_or(ProcEnd::Exited(-1)),
        output,
    }
}

fn pipe_lines(r: impl std::io::Read, tx: Sender<String>) {
    let mut br = BufReader::new(r);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        match br.read_until(b'\n', &mut buf) {
            Ok(0) | Err(_) => break,
            Ok(_) => {
                while buf.last() == Some(&b'\n') || buf.last() == Some(&b'\r') {
                    buf.pop();
                }
                if tx.send(String::from_utf8_lossy(&buf).into_owned()).is_err() {
                    break;
                }
            }
        }
    }
}

fn run_quiet(cmd: Command, cancel: Option<&AtomicBool>, timeout: Option<Duration>) -> ProcOutcome {
    run_proc(cmd, cancel, timeout, &mut |_| {})
}

// =========================================================================
// Run directories
// =========================================================================

#[cfg(unix)]
pub fn user_id() -> u32 {
    // SAFETY: a plain system call without arguments.
    unsafe { geteuid() }
}

/// The folder that holds all run directories. Other users share the temporary folder of Linux, so there each user has
/// an own one.
pub fn native_run_root() -> std::io::Result<PathBuf> {
    #[cfg(windows)]
    let name = "fpgaflow_runs".to_string();
    #[cfg(unix)]
    let name = format!("fpgaflow_runs_{}", user_id());
    let base = std::env::temp_dir().join(name);
    private_dir(&base)?;
    Ok(base)
}

/// Creates a folder that only this user can open, or checks that the existing one is such a folder: another user could
/// have put a folder or a link there first, to change files of a build or to have it write elsewhere.
pub fn private_dir(path: &Path) -> std::io::Result<()> {
    #[cfg(windows)]
    return fs::create_dir_all(path);
    #[cfg(unix)]
    {
        use std::os::unix::fs::{DirBuilderExt, MetadataExt, PermissionsExt};
        let made = fs::DirBuilder::new().recursive(true).mode(0o700).create(path);
        let found = fs::symlink_metadata(path).map_err(|e| made.err().unwrap_or(e))?;
        if !found.is_dir() || found.uid() != user_id() {
            return Err(std::io::Error::other(format!(
                "{} is not a folder of this user. Remove it, or set TMPDIR to a folder of your own",
                path.display()
            )));
        }
        if found.mode() & 0o777 != 0o700 {
            fs::set_permissions(path, fs::Permissions::from_mode(0o700))?;
        }
        Ok(())
    }
}

static RUN_COUNTER: AtomicU64 = AtomicU64::new(0);
/// Run directories of one kind kept in the run root; older ones are deleted.
pub const KEEP_RUN_DIRS: usize = 20;

/// A fresh, unique run directory `<kind>_<millis>_<pid>_<n>` under the run root. The oldest
/// directories of the same kind beyond the newest KEEP_RUN_DIRS are removed, except those of
/// another build that is still running.
pub fn new_run_dir(kind: &str) -> std::io::Result<PathBuf> {
    let base = native_run_root()?;
    let expired = expired_run_dirs(&base, kind);
    remove_expired(&expired);
    create_run_dir(&base, kind)
}

/// A folder for one test. Unlike a run folder, tests that run at the same time never remove it.
#[cfg(test)]
pub(crate) fn test_dir() -> std::io::Result<PathBuf> {
    create_run_dir(&native_run_root()?, "unittest")
}

fn create_run_dir(base: &Path, kind: &str) -> std::io::Result<PathBuf> {
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0);
    let n = RUN_COUNTER.fetch_add(1, Ordering::Relaxed);
    let p = base.join(format!("{}_{}_{}_{}", kind, stamp, std::process::id(), n));
    fs::create_dir_all(&p)?;
    Ok(p)
}

// Choose the retirement set before creating this run. Directory entries
// already carry the type and modification time on Windows.
fn expired_run_dirs(base: &Path, kind: &str) -> Vec<PathBuf> {
    let prefix = format!("{kind}_");
    let Ok(rd) = fs::read_dir(base) else { return Vec::new() };
    let mut dirs: Vec<_> = rd.flatten().filter_map(|entry| {
        if !entry.file_name().to_string_lossy().starts_with(&prefix)
            || !entry.file_type().ok()?.is_dir()
        {
            return None;
        }
        let modified = entry.metadata().ok()?.modified().ok()?;
        Some((modified, entry.path()))
    }).collect();
    if dirs.len() < KEEP_RUN_DIRS {
        return Vec::new();
    }
    dirs.sort_by_key(|d| std::cmp::Reverse(d.0));
    dirs.into_iter()
        .skip(KEEP_RUN_DIRS.saturating_sub(1))
        .map(|(_, path)| path)
        .filter(|path| !owner_is_running(path))
        .collect()
}

// A long build must not lose its folder when many short ones start beside it.
fn owner_is_running(path: &Path) -> bool {
    let name = path.file_name().unwrap_or_default().to_string_lossy();
    let mut fields = name.rsplit('_');
    let (Some(_), Some(pid), Some(_), Some(_)) = (fields.next(), fields.next(), fields.next(), fields.next()) else {
        return false;
    };
    pid.parse().is_ok_and(|pid: u32| pid != std::process::id() && process_is_running(pid))
}

#[cfg(windows)]
fn process_is_running(pid: u32) -> bool {
    use windows_sys::Win32::Foundation::{CloseHandle, STILL_ACTIVE};
    use windows_sys::Win32::System::Threading::{GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION};
    // SAFETY: the handle is checked, used only here and closed once. `code` outlives the call.
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if handle.is_null() {
            return false;
        }
        let mut code = 0;
        let running = GetExitCodeProcess(handle, &mut code) != 0 && code == STILL_ACTIVE as u32;
        CloseHandle(handle);
        running
    }
}

#[cfg(not(windows))]
fn process_is_running(pid: u32) -> bool {
    Command::new("kill").args(["-0", &pid.to_string()]).stderr(Stdio::null()).status().is_ok_and(|s| s.success())
}

fn remove_expired(expired: &[PathBuf]) {
    for path in expired {
        let _ = fs::remove_dir_all(path);
    }
}

// Overlap old artifact removal with input staging. The scope must join
// before lookup, including when preparation fails or is cancelled.
fn prepare_build<T>(base: &Path, stage: impl FnOnce() -> T) -> T {
    let expired = expired_run_dirs(base, "build");
    if expired.is_empty() {
        return stage();
    }
    std::thread::scope(|scope| {
        if std::thread::Builder::new().spawn_scoped(scope, || remove_expired(&expired)).is_err() {
            remove_expired(&expired);
        }
        stage()
    })
}

/// A user-supplied relative file name, checked: no absolute paths, no `..`, no characters that
/// could break a tool script.
pub fn safe_rel_path(name: &str) -> Option<PathBuf> {
    let n = name.trim();
    if n.is_empty()
        || n.chars().any(|c| c.is_control() || matches!(c, '"' | ';' | '*' | '?' | '<' | '>' | '|'))
    {
        return None;
    }
    let p = Path::new(n);
    if p.is_absolute() || n.starts_with('/') || n.starts_with('\\') || n.contains(':') {
        return None;
    }
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::Normal(x) => out.push(x),
            Component::CurDir => {}
            _ => return None,
        }
    }
    if out.as_os_str().is_empty() {
        None
    } else {
        Some(out)
    }
}

/// Whether a name can stand between quotes in a tool script.
fn quotable(name: &str) -> bool {
    !name.contains(|c: char| c == '"' || c.is_control())
}

/// Resolves a read-only source file named in `design.cfg` (`SRCS=`). Shared relative sources
/// such as `../common/acc.v` are allowed, while unquotable names, alternate data streams, and
/// network shares are rejected.
pub fn resolve_source_path(project: &Path, name: &str) -> Result<PathBuf, String> {
    project_file(project, name)
}

/// A file that a project names. It may lie outside of the project, which shared sources do: `..`, an absolute path and a
/// link all work. Refuses what a tool script cannot quote, another data stream of a file, and a network share, because
/// just looking for the file there signs in to a server.
fn project_file(project: &Path, name: &str) -> Result<PathBuf, String> {
    if !quotable(name) {
        return Err("A quote or a control character in a file name breaks the tool scripts. Rename the file.".into());
    }
    #[cfg(windows)]
    {
        use std::path::Prefix;
        let mut parts = Path::new(name).components().peekable();
        let local = match parts.next_if(|part| matches!(part, Component::Prefix(_))) {
            Some(Component::Prefix(p)) => {
                if matches!(p.kind(), Prefix::Disk(_)) && parts.peek() != Some(&Component::RootDir) {
                    return Err("Write a path with a drive letter in full, such as D:/lib/uart.v.".into());
                }
                matches!(p.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_))
            }
            _ => !name.replace('\\', "/").starts_with("//"),
        };
        if !local {
            return Err("The file is on a network share. Copy it to this computer, or give the share a drive letter.".into());
        }
        if parts.any(|part| part.as_os_str().to_string_lossy().contains(':')) {
            return Err("A colon can only follow a drive letter.".into());
        }
    }
    Ok(project.join(name))
}

/// Verilog identifier usable as a top-module name in tool scripts.
pub fn valid_identifier(s: &str) -> bool {
    let mut ch = s.chars();
    match ch.next() {
        Some(c) if c.is_ascii_alphabetic() || c == '_' => {}
        _ => return false,
    }
    ch.all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '$')
}

fn fwd(p: &Path) -> String {
    p.to_string_lossy().replace('\\', "/")
}

/// Path as a Verilog string literal body.
fn verilog_str(p: &Path) -> String {
    fwd(p).replace('"', "\\\"")
}

// =========================================================================
// The engine and database installer share the same accelerated implementation.
pub use crate::chipdb::sha256_hex;

// =========================================================================
// Pure-Rust Constraint Parser & Translator (PCF <-> LPF <-> PDC <-> SDC)
// =========================================================================

pub const CONSTRAINT_FORMATS: [&str; 8] = ["pcf", "lpf", "pdc", "sdc", "xdc", "cst", "ccf", "qsf"];

#[derive(Clone, Debug, Default)]
pub struct ParsedConstraints {
    pub pins: BTreeMap<String, String>,
    pub io_types: BTreeMap<String, String>,
    /// Single-ended I/O settings, keyed by XDC port and property.
    pub xdc_io: BTreeMap<String, BTreeMap<String, String>>,
    pub ccf_io: BTreeMap<String, BTreeMap<String, String>>,
    /// Explicit Gowin electrical properties, indexed by port bit.
    pub cst_io: BTreeMap<String, BTreeMap<String, String>>,
    pub clocks: BTreeMap<String, f64>, // port -> MHz
    pub notes: Vec<String>,
}

/// Byte offset of `needle` (ASCII) in `hay`, ignoring ASCII case. The offset is always a char
/// boundary of `hay` because the matched bytes are ASCII.
fn find_ascii_ci(hay: &str, needle: &str) -> Option<usize> {
    let n = needle.as_bytes();
    if n.is_empty() || hay.len() < n.len() {
        return None;
    }
    hay.as_bytes().windows(n.len()).position(|w| w.eq_ignore_ascii_case(n))
}

fn starts_with_ci(s: &str, prefix: &str) -> bool {
    s.len() >= prefix.len() && s.as_bytes()[..prefix.len()].eq_ignore_ascii_case(prefix.as_bytes())
}

pub fn parse_constraints_text(fmt: &str, text: &str) -> ParsedConstraints {
    let mut c = ParsedConstraints::default();
    let f = fmt.to_lowercase();
    if f == "xdc" { return artix7::parse(text); }
    if f == "qsf" { return cyclonev::parse(text); }
    if f == "ccf" { return gatemate::parse(text); }
    if f == "cst" { return gowin::parse(text); }
    for raw in text.lines() {
        let line = raw.split('#').next().unwrap_or("").trim();
        if line.is_empty() || line.starts_with("//") {
            continue;
        }
        if f == "pcf" || line.starts_with("set_io") || line.starts_with("set_frequency") {
            let toks: Vec<&str> = line.split_whitespace().collect();
            if toks.first() == Some(&"set_io") || toks.first() == Some(&"set_io_ff") {
                let mut i = 1;
                let mut positional = Vec::new();
                while i < toks.len() {
                    let t = toks[i];
                    if t.starts_with('-') {
                        match t {
                            "-pullup" | "-pullup_resistor" | "-io_std" | "-io_standard" => {
                                i += 2;
                            }
                            _ => {
                                i += 1;
                            }
                        }
                    } else {
                        positional.push(t);
                        i += 1;
                    }
                }
                if positional.len() >= 2 {
                    c.pins.insert(positional[0].to_string(), positional[1].to_string());
                } else {
                    c.notes.push(format!("Note: incomplete set_io statement: {}", line));
                }
            } else if toks.first() == Some(&"set_frequency") && toks.len() >= 3 {
                if let Ok(mhz) = toks[2].parse::<f64>() {
                    if mhz.is_finite() && mhz > 0.0 {
                        c.clocks.insert(toks[1].to_string(), mhz);
                    } else {
                        c.notes.push(format!("Note: invalid clock frequency: {}", line));
                    }
                }
            } else if !toks.is_empty() {
                c.notes.push(format!("Note: statement not translated: {}", line));
            }
        } else if f == "lpf"
            || starts_with_ci(line, "LOCATE ")
            || starts_with_ci(line, "FREQUENCY ")
            || starts_with_ci(line, "PERIOD ")
            || starts_with_ci(line, "IOBUF ")
        {
            let clean = line.trim_end_matches(';').trim();
            if starts_with_ci(clean, "LOCATE COMP") {
                let quoted = extract_quoted(clean);
                if quoted.len() >= 2 {
                    c.pins.insert(quoted[0].clone(), quoted[1].clone());
                }
            } else if starts_with_ci(clean, "IOBUF PORT") {
                let quoted = extract_quoted(clean);
                if let Some(port) = quoted.first() {
                    if let Some(pos) = find_ascii_ci(clean, "IO_TYPE=") {
                        let val = clean[pos + 8..]
                            .split_whitespace()
                            .next()
                            .unwrap_or("LVCMOS33")
                            .trim_matches('"');
                        c.io_types.insert(port.clone(), val.to_string());
                    }
                }
            } else if starts_with_ci(clean, "FREQUENCY PORT")
                || starts_with_ci(clean, "FREQUENCY NET")
                || starts_with_ci(clean, "PERIOD PORT")
                || starts_with_ci(clean, "PERIOD NET")
            {
                let is_period = starts_with_ci(clean, "PERIOD ");
                let quoted = extract_quoted(clean);
                if let Some(port) = quoted.first() {
                    // Locate value + optional unit after the closing quote of the port name.
                    let after_port = clean
                        .find('"')
                        .and_then(|q1| clean[q1 + 1..].find('"').map(|q2| &clean[q1 + 1 + q2 + 1..]))
                        .unwrap_or(clean);
                    let mut it = after_port.split_whitespace();
                    let mut parsed_clock = None;
                    while let Some(w) = it.next() {
                        if let Ok(val) = w.parse::<f64>() {
                            let unit = it.next().map(|u| u.to_ascii_uppercase());
                            let mhz = if val.is_finite() && val > 0.0 {
                                match unit.as_deref() {
                                    Some("MHZ") => Some(val),
                                    Some("GHZ") => Some(val * 1000.0),
                                    Some("KHZ") => Some(val * 1e-3),
                                    Some("HZ") => Some(val * 1e-6),
                                    Some("NS") => Some(1000.0 / val),
                                    Some("PS") => Some(1_000_000.0 / val),
                                    Some("US") => Some(1.0 / val),
                                    Some("MS") => Some(1e-3 / val),
                                    Some("S") => Some(1e-6 / val),
                                    None => Some(if is_period { 1000.0 / val } else { val }),
                                    Some(_) => None,
                                }
                            } else {
                                None
                            };
                            parsed_clock = mhz.filter(|m| m.is_finite() && *m > 0.0);
                            break;
                        }
                    }
                    if let Some(mhz) = parsed_clock {
                        c.clocks.insert(port.clone(), mhz);
                    } else {
                        c.notes.push(format!("Note: invalid LPF clock constraint: {}", clean));
                    }
                }
            } else {
                c.notes.push(format!("Note: statement not translated: {}", clean));
            }
        } else if f == "pdc" || f == "sdc" || line.starts_with("ldc_") || line.starts_with("create_clock") {
            if line.starts_with("ldc_set_location") {
                if let (Some(site), Some(port)) = (extract_braced_after(line, "-site"), extract_get_port(line)) {
                    c.pins.insert(port, site);
                }
            } else if line.starts_with("ldc_set_port") {
                let port = extract_get_port(line);
                let iob = extract_braced_after(line, "-iobuf");
                match (port, iob) {
                    (Some(p), Some(attrs)) => {
                        for kv in attrs.split_whitespace() {
                            if let Some(v) = kv.strip_prefix("IO_TYPE=") {
                                c.io_types.insert(p.clone(), v.to_string());
                            }
                        }
                    }
                    _ => c.notes.push(format!("Note: statement not translated: {}", line)),
                }
            } else if line.starts_with("create_clock") {
                if let (Some(period), Some(port)) = (extract_number_after(line, "-period"), extract_get_port(line)) {
                    if period.is_finite() && period > 0.0 {
                        let mhz = 1000.0 / period;
                        if mhz.is_finite() && mhz > 0.0 {
                            c.clocks.insert(port, mhz);
                        }
                    } else {
                        c.notes.push(format!("Note: invalid clock period: {}", line));
                    }
                }
            } else {
                c.notes.push(format!("Note: statement not translated: {}", line));
            }
        }
    }
    c
}

pub fn write_constraints_text(c: &ParsedConstraints, to_fmt: &str) -> String {
    let mut out = String::new();
    match to_fmt.to_lowercase().as_str() {
        "xdc" => return artix7::write(c),
        "qsf" => return cyclonev::write(c),
        "ccf" => return gatemate::write(c),
        "cst" => return gowin::write(c),
        "pcf" => {
            for (port, pin) in &c.pins {
                out.push_str(&format!("set_io {} {}\n", port, pin));
            }
            for (clk, mhz) in &c.clocks {
                out.push_str(&format!("set_frequency {} {:.3}\n", clk, mhz));
            }
        }
        "lpf" => {
            for (port, pin) in &c.pins {
                out.push_str(&format!("LOCATE COMP \"{}\" SITE \"{}\";\n", port, pin));
                let iotype = c.io_types.get(port).map(|s| s.as_str()).unwrap_or("LVCMOS33");
                out.push_str(&format!("IOBUF PORT \"{}\" IO_TYPE={};\n", port, iotype));
            }
            for (clk, mhz) in &c.clocks {
                out.push_str(&format!("FREQUENCY PORT \"{}\" {:.3} MHZ;\n", clk, mhz));
            }
        }
        "pdc" => {
            for (port, pin) in &c.pins {
                out.push_str(&format!("ldc_set_location -site {{{}}} [get_ports {{{}}}]\n", pin, port));
                let iotype = c.io_types.get(port).map(|s| s.as_str()).unwrap_or("LVCMOS33");
                out.push_str(&format!("ldc_set_port -iobuf {{IO_TYPE={}}} [get_ports {{{}}}]\n", iotype, port));
            }
            for (clk, mhz) in &c.clocks {
                let per = if *mhz > 0.0 { 1000.0 / mhz } else { 20.0 };
                out.push_str(&format!("create_clock -name {{{}}} -period {:.3} [get_ports {{{}}}]\n", clk, per, clk));
            }
        }
        "sdc" => {
            for (clk, mhz) in &c.clocks {
                let per = if *mhz > 0.0 { 1000.0 / mhz } else { 20.0 };
                out.push_str(&format!("create_clock -name {} -period {:.3} [get_ports {{{}}}]\n", clk, per, clk));
            }
            if !c.pins.is_empty() {
                out.push_str("# Note: SDC carries timing only; pin locations omitted.\n");
            }
        }
        _ => {}
    }
    out
}

/// Translates constraint text. Returns (ok, translated text, log). An unknown format is an error.
pub fn native_translate_constraints(from_fmt: &str, to_fmt: &str, text: &str) -> (bool, String, String) {
    let from = from_fmt.trim().to_lowercase();
    let to = to_fmt.trim().to_lowercase();
    for (role, f) in [("input", &from), ("output", &to)] {
        if !CONSTRAINT_FORMATS.contains(&f.as_str()) {
            return (
                false,
                String::new(),
                format!(
                    "Unknown {} constraint format '{}': expected one of pcf, lpf, pdc, sdc, xdc, cst, ccf, qsf",
                    role, f
                ),
            );
        }
    }
    let c = parse_constraints_text(&from, text);
    if matches!(from.as_str(), "xdc" | "cst" | "ccf" | "qsf") && !c.notes.is_empty() {
        return (false, String::new(), c.notes.join("\n"));
    }
    let out = write_constraints_text(&c, &to);
    let mut log = format!(
        "Translated {} pins and {} clocks ({} to {})",
        c.pins.len(),
        c.clocks.len(),
        from.to_uppercase(),
        to.to_uppercase()
    );
    if (to == "cst" || to == "ccf" || to == "qsf") && !c.clocks.is_empty() {
        log.push_str("\nSet the clock frequency in Build for this format.");
    }
    if to != "xdc" && !c.xdc_io.is_empty() {
        log.push_str("\nNote: XDC DRIVE, SLEW and PULLTYPE settings were omitted. Review the target board's electrical requirements.");
    }
    if to == "sdc" && !c.pins.is_empty() {
        log.push_str("\nNote: SDC carries timing only; pin locations were omitted.");
    }
    for n in &c.notes {
        log.push('\n');
        log.push_str(n);
    }
    (true, out, log)
}

fn extract_quoted(s: &str) -> Vec<String> {
    let mut res = Vec::new();
    let mut in_q = false;
    let mut cur = String::new();
    for ch in s.chars() {
        if ch == '"' {
            if in_q {
                res.push(cur.clone());
                cur.clear();
                in_q = false;
            } else {
                in_q = true;
            }
        } else if in_q {
            cur.push(ch);
        }
    }
    res
}

fn extract_braced_after(s: &str, flag: &str) -> Option<String> {
    let pos = s.find(flag)?;
    let rest = s[pos + flag.len()..].trim_start();
    if let Some(r) = rest.strip_prefix('{') {
        let end = r.find('}')?;
        Some(r[..end].trim().to_string())
    } else {
        rest.split_whitespace().next().map(|w| w.trim_matches('"').to_string())
    }
}

fn extract_get_port(s: &str) -> Option<String> {
    let pos = s.find("get_ports")?;
    let rest = s[pos + 9..].trim_start();
    // Handle both braced `{din[0]}` and unbraced `[get_ports din[0]]` with nested brackets.
    let inner = if let Some(r) = rest.strip_prefix('{') {
        let mut depth = 1usize;
        let mut end = None;
        for (i, ch) in r.char_indices() {
            match ch {
                '{' => depth += 1,
                '}' => {
                    depth -= 1;
                    if depth == 0 {
                        end = Some(i);
                        break;
                    }
                }
                _ => {}
            }
        }
        &r[..end?]
    } else {
        let mut depth = 1usize;
        let mut end = None;
        for (i, ch) in rest.char_indices() {
            match ch {
                '[' => depth += 1,
                ']' => {
                    depth -= 1;
                    if depth == 0 {
                        end = Some(i);
                        break;
                    }
                }
                _ => {}
            }
        }
        &rest[..end?]
    };
    let inner = inner.trim().trim_matches('"').trim();
    if inner.is_empty() {
        None
    } else {
        Some(inner.to_string())
    }
}

fn extract_number_after(s: &str, flag: &str) -> Option<f64> {
    let pos = s.find(flag)?;
    let rest = s[pos + flag.len()..].trim_start();
    rest.split_whitespace().next()?.parse::<f64>().ok()
}

// =========================================================================
// Package pins for --auto-pins (all four families)
// =========================================================================

/// Sort key for pin names: letters first, then the number (A2 < A10 < B1; 2 < 10).
fn pin_sort_key(p: &str) -> (String, u64, String) {
    let letters: String = p.chars().filter(|c| !c.is_ascii_digit()).collect();
    let digits: String = p.chars().filter(|c| c.is_ascii_digit()).collect();
    (letters, digits.parse().unwrap_or(0), p.to_string())
}

/// Package pins from the open databases, sorted naturally. Empty when the database is missing. `trial` leaves out the
/// pins that a build must not choose by itself.
fn load_package_pins(tc: &NativeToolchain, dev: &DeviceRow, pkg: &str, trial: bool) -> Vec<String> {
    let mut pins = Vec::new();
    match dev.flow.as_str() {
        "ice40" => {
            let path = tc.icebox_dir().join(format!("chipdb-{}.txt", dev.die_name()));
            if let Ok(txt) = fs::read_to_string(path) {
                pins.extend(ice40_package_pins(dev, pkg, &txt, trial).into_iter().map(|(pin, ..)| pin));
            }
        }
        "ecp5" | "machxo2" => {
            let mut mapped = lattice_parts::translated_pins(&dev.device, pkg);
            if !mapped.is_empty() {
                mapped.sort_by_key(|p| pin_sort_key(p));
                return mapped;
            }
            let fam = if dev.flow == "ecp5" { "ECP5" } else { dev.family.as_str() };
            let die = lattice_parts::machxo_die(&dev.device, pkg).unwrap_or_else(|| dev.die_name());
            let path = tc.trellis_db_for(&dev.flow).join(fam).join(die).join("iodb.json");
            if let Ok(txt) = fs::read_to_string(path) {
                if let Ok(v) = serde_json::from_str::<Value>(&txt) {
                    if let Some(obj) = v.get("packages").and_then(|p| p.get(pkg)).and_then(|o| o.as_object()) {
                        pins.extend(obj.keys().cloned());
                    }
                }
            }
        }
        "nexus" => {
            // iodb.json: "packages" is a list; each pad lists its pin per package ("-" = not bonded)
            let path = tc.oxide_lifcl_dir().join(dev.die_name()).join("iodb.json");
            if let Ok(txt) = fs::read_to_string(path) {
                if let Ok(v) = serde_json::from_str::<Value>(&txt) {
                    let idx = v
                        .get("packages")
                        .and_then(|p| p.as_array())
                        .and_then(|a| a.iter().position(|x| x.as_str() == Some(pkg)));
                    if let (Some(i), Some(pads)) = (idx, v.get("pads").and_then(|p| p.as_array())) {
                        for pad in pads {
                            // general-purpose IO only: D-PHY, SerDes and ADC pads have no PIO
                            let pio = pad.get("pio").and_then(|x| x.as_i64()).unwrap_or(-1);
                            let bank = pad.get("bank").and_then(|x| x.as_i64()).unwrap_or(-1);
                            if trial && (pio < 0 || !(0..=15).contains(&bank)) {
                                continue;
                            }
                            if let Some(pin) = pad
                                .get("pins")
                                .and_then(|p| p.as_array())
                                .and_then(|a| a.get(i))
                                .and_then(|x| x.as_str())
                            {
                                if pin != "-" {
                                    pins.push(pin.to_string());
                                }
                            }
                        }
                    }
                }
            }
        }
        _ => {}
    }
    pins.sort_by_key(|p| pin_sort_key(p));
    pins.dedup();
    pins
}

/// Removes the assignments to pins that are not in `known`. Returns them as "port pin".
fn drop_missing_pins(pins: &mut BTreeMap<String, String>, known: &[String]) -> Vec<String> {
    let mut missing = Vec::new();
    pins.retain(|port, pin| {
        let found = known.iter().any(|k| k.eq_ignore_ascii_case(pin));
        if !found {
            missing.push(format!("{port} {pin}"));
        }
        found
    });
    missing
}

fn ice40_pins_key(dev: &DeviceRow, pkg: &str) -> String {
    if dev.nextpnr_name() == "hx4k" || dev.nextpnr_name() == "lp4k" {
        format!("{}:4k", pkg)
    } else {
        pkg.to_string()
    }
}

/// Read the installed chip database first. Patched nextpnr has additional
/// packages supplied by Project Combine. UltraLite LED pads require an
/// explicitly instantiated SB_IO_OD, so never auto-assign ordinary I/O there.
fn ice40_package_pins(dev: &DeviceRow, pkg: &str, text: &str, trial: bool) -> Vec<(String, (u32, u32))> {
    let key = ice40_pins_key(dev, pkg);
    let mut pins = Vec::new();
    let mut active = false;
    for line in text.lines() {
        if line.starts_with('.') {
            if active { break; }
            active = line.strip_prefix(".pins ").is_some_and(|p| p.trim() == key);
        } else if active {
            let mut fields = line.split_whitespace();
            if let (Some(pin), Some(x), Some(y), Some(z)) =
                (fields.next(), fields.next(), fields.next(), fields.next()) {
                if let (Ok(x), Ok(y), Ok(z)) = (x.parse(), y.parse(), z.parse()) {
                    pins.push((pin, x, y, z));
                }
            }
        }
    }
    if pins.is_empty() {
        pins = lattice_parts::extra_ice40_pins(dev.die_name(), &key);
    }
    pins.into_iter()
        .filter(|&(_, x, y, z)| !(trial && dev.die_name() == "ul1k" && y == 15
            && (x == 2 || x == 10 || (x == 3 && z == 0))))
        .map(|(pin, x, y, _)| (pin.to_string(), (x, y)))
        .collect()
}

/// iCE40 package pins that feed a global buffer (best for the clock).
fn ice40_gbuf_pins(tc: &NativeToolchain, dev: &DeviceRow, pkg: &str) -> Vec<String> {
    let path = tc.icebox_dir().join(format!("chipdb-{}.txt", dev.die_name()));
    let Ok(txt) = fs::read_to_string(path) else {
        return Vec::new();
    };
    let pin_xy = ice40_package_pins(dev, pkg, &txt, true);
    let gbuf_xy: HashSet<(u32, u32)> = txt.lines()
        .skip_while(|l| l.trim() != ".gbufin").skip(1)
        .take_while(|l| !l.starts_with('.'))
        .filter_map(|l| {
            let mut fields = l.split_whitespace();
            Some((fields.next()?.parse().ok()?, fields.next()?.parse().ok()?))
        }).collect();
    let mut out: Vec<String> = pin_xy
        .into_iter()
        .filter(|(_, xy)| gbuf_xy.contains(xy))
        .map(|(p, _)| p)
        .collect();
    out.sort_by_key(|p| pin_sort_key(p));
    out
}

// =========================================================================
// Native Live HDL Linter (iverilog + ghdl)
// =========================================================================

pub fn run_native_lint(
    tc: &NativeToolchain,
    root: &Path,
    files: Vec<(String, String)>,
) -> crate::core::LintReport {
    use crate::core::LintReport;
    let Ok(work) = new_run_dir("lint") else {
        return LintReport::incomplete("Lint: cannot create a work directory");
    };

    let mut vlog_paths = Vec::new();
    let mut vhdl_paths = Vec::new();
    let sources: Vec<&str> = files.iter().map(|(_, content)| content.as_str()).collect();
    for (name, content) in crate::core::vhdl_order(&sources).into_iter().map(|i| &files[i]) {
        let Some(rel) = safe_rel_path(name) else {
            return LintReport::incomplete(format!("Cannot check file name {name}"));
        };
        let fp = work.join(&rel);
        if let Some(parent) = fp.parent() {
            let _ = fs::create_dir_all(parent);
        }
        if let Err(e) = fs::write(&fp, content.replace("\r\n", "\n")) {
            return LintReport::incomplete(format!("Cannot prepare {name} for lint: {e}"));
        }
        let low = name.to_lowercase();
        if low.ends_with(".v") || low.ends_with(".sv") {
            vlog_paths.push(fp);
        } else if low.ends_with(".vhd") || low.ends_with(".vhdl") {
            vhdl_paths.push(fp);
        }
    }

    let mut diags = Vec::new();
    let mut parts = Vec::new();
    let mut tools_ok = true;

    if !vlog_paths.is_empty() {
        if let Some(ref iv) = tc.iverilog {
            let check = |cells: Option<&Path>| {
                let mut cmd = tc.cmd(iv);
                cmd.args(["-g2012", "-Wall", "-t", "null"])
                    .arg(format!("-I{}", work.display()))
                    .arg(format!("-I{}", root.join("lib").join("fw").display()));
                if let Some(dir) = cells {
                    cmd.arg("-y").arg(dir);
                }
                cmd.args(&vlog_paths);
                run_quiet(cmd, None, Some(Duration::from_secs(60)))
            };
            let mut o = check(None);
            // Cells of the device, such as a PLL, are not in the project. Check their use
            // against the ports and parameters in the synthesis library.
            let cells = primitives::cell_interfaces(&tc.share_dir, &o.output, &sources);
            if !cells.is_empty() {
                let dir = work.join(".cells");
                let written = fs::create_dir(&dir).and_then(|()| {
                    cells.iter().try_for_each(|(name, text)| fs::write(dir.join(format!("{name}.v")), text))
                });
                if let Err(e) = written {
                    let _ = fs::remove_dir_all(&work);
                    return LintReport::incomplete(format!("Cannot prepare the device cells for lint: {e}"));
                }
                o = check(Some(&dir));
            }
            for line in o.output.lines() {
                // An input that a device cell leaves open has a fixed value in the device.
                if line.contains("with dangling input port")
                    && cells.keys().any(|name| line.contains(&format!("module {name} with")))
                {
                    continue;
                }
                if let Some(d) = parse_diag_win_or_unix(line) {
                    diags.push(d);
                }
            }
            tools_ok &= o.end == ProcEnd::Exited(0);
            parts.push(match o.end {
                ProcEnd::Exited(0) => "Verilog OK".to_string(),
                ProcEnd::Exited(_) => "Verilog has errors".to_string(),
                ProcEnd::TimedOut => "Verilog: iverilog timed out".to_string(),
                _ => "Verilog: iverilog could not run".to_string(),
            });
        } else {
            tools_ok = false;
            parts.push("Verilog not checked (iverilog not installed)".to_string());
        }
    }

    if !vhdl_paths.is_empty() {
        if let Some(ref gh) = tc.ghdl {
            let mut cmd = tc.cmd(gh);
            cmd.args(["-s", "--std=08"]).arg(format!("--workdir={}", work.display()));
            for p in &vhdl_paths {
                cmd.arg(p);
            }
            let o = run_quiet(cmd, None, Some(Duration::from_secs(60)));
            for line in o.output.lines() {
                if let Some(d) = parse_diag_win_or_unix(line) {
                    diags.push(d);
                }
            }
            tools_ok &= o.end == ProcEnd::Exited(0);
            parts.push(match o.end {
                ProcEnd::Exited(0) => "VHDL OK".to_string(),
                ProcEnd::Exited(_) => "VHDL has errors".to_string(),
                ProcEnd::TimedOut => "VHDL: ghdl timed out".to_string(),
                _ => "VHDL: ghdl could not run".to_string(),
            });
        } else {
            tools_ok = false;
            parts.push("VHDL not checked (ghdl not installed)".to_string());
        }
    }

    let _ = fs::remove_dir_all(&work);
    LintReport::finish(diags, parts, tools_ok)
}

fn parse_diag_win_or_unix(line: &str) -> Option<Diagnostic> {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return None;
    }
    // Windows drive-letter prefix (X:\path\foo.v:12: ...)
    let skip = if trimmed.len() >= 2 && trimmed.as_bytes()[1] == b':' {
        2
    } else {
        0
    };
    let rest = &trimmed[skip..];
    let parts: Vec<&str> = rest.splitn(4, ':').collect();
    if parts.len() < 3 {
        return None;
    }
    let full_file = format!("{}{}", &trimmed[..skip], parts[0].trim());
    let base = Path::new(&full_file)
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or(full_file);
    let low = base.to_lowercase();
    if !(low.ends_with(".v")
        || low.ends_with(".sv")
        || low.ends_with(".vh")
        || low.ends_with(".vhd")
        || low.ends_with(".vhdl"))
    {
        return None;
    }
    let ln = parts[1].trim().parse::<usize>().ok()?;
    let (col, msg) = if parts.len() >= 4 {
        if let Ok(c) = parts[2].trim().parse::<usize>() {
            (c, parts[3].trim().to_string())
        } else {
            (1, format!("{}: {}", parts[2].trim(), parts[3].trim()))
        }
    } else {
        (1, parts[2].trim().to_string())
    };
    // Icarus emits this second location immediately after its warning.
    // It points at the previous directive, not at a separate HDL error.
    if msg.starts_with("...: The inherited timescale is here") {
        return None;
    }
    let ml = msg.to_lowercase();
    let is_warn = ml.contains("warning") || ml.contains("note:");
    Some(Diagnostic {
        file: base,
        line: ln,
        col,
        is_error: !is_warn,
        message: msg,
    })
}

// =========================================================================
// Native simulation (RTL / post-route / both / VHDL-2008)
// =========================================================================

pub fn is_tb_name(name: &str) -> bool {
    let l = name.to_lowercase();
    let stem = l.rsplit(['/', '\\']).next().unwrap_or(&l);
    let stem = stem.split('.').next().unwrap_or(stem);
    stem.starts_with("tb_") || stem.ends_with("_tb") || stem == "tb" || stem.starts_with("test_") || stem.ends_with("_test")
}

fn is_verilog_name(name: &str) -> bool {
    let l = name.to_lowercase();
    l.ends_with(".v") || l.ends_with(".sv")
}

fn find_vcd(dir: &Path, preferred: &Path) -> Option<PathBuf> {
    if preferred.is_file() {
        return Some(preferred.to_path_buf());
    }
    fs::read_dir(dir).ok()?.flatten().map(|e| e.path()).find(|p| {
        p.extension()
            .map(|x| x.to_string_lossy().eq_ignore_ascii_case("vcd"))
            .unwrap_or(false)
    })
}

pub fn run_native_sim(
    tc: &NativeToolchain,
    mut req: SimRequest,
    tx: Sender<SimEvent>,
    repaint: impl Fn() + Send + 'static,
) {
    let log = |s: String| {
        let _ = tx.send(SimEvent::Log(s));
        repaint();
    };
    let finish = |self_check: bool, rc: i32, vcd: Option<PathBuf>| {
        let _ = tx.send(SimEvent::SelfCheck(self_check));
        let _ = tx.send(SimEvent::Done(rc, vcd));
        repaint();
    };
    if let Err((code, text)) = system_build::prepare_simulation(&tc, &mut req, &log) {
        log(text);
        finish(false, code, None);
        return;
    }
    let sim_dir = match new_run_dir("sim") {
        Ok(d) => d,
        Err(e) => {
            log(format!("Cannot create a simulation directory: {}", e));
            finish(false, EXIT_REFUSED, None);
            return;
        }
    };
    let deadline = (req.max_seconds > 0).then(|| Instant::now() + Duration::from_secs(req.max_seconds));
    let cancel = Arc::clone(&req.cancel);

    // Runs one tool, streaming its output. Err(rc) when the simulation must stop.
    let step = |cmd: Command, timed: bool| -> Result<i32, i32> {
        let timeout = if timed {
            deadline.map(|d| d.saturating_duration_since(Instant::now()))
        } else {
            None
        };
        let out = run_proc(cmd, Some(cancel.as_ref()), timeout, &mut |l| {
            let _ = tx.send(SimEvent::Log(l.to_string()));
            repaint();
        });
        match out.end {
            ProcEnd::Exited(rc) => Ok(rc),
            ProcEnd::Cancelled => {
                log("Simulation cancelled.".into());
                Err(EXIT_CANCELLED)
            }
            ProcEnd::TimedOut => {
                log(format!(
                    "Simulation stopped: no $finish within {} s (time limit).",
                    req.max_seconds
                ));
                Err(124)
            }
            ProcEnd::SpawnFailed(e) => {
                log(format!("Could not start the simulator: {}", e));
                Err(-1)
            }
        }
    };

    // Memory initialisation files of the project next to the simulation, then the editor files.
    if let Some(dd) = req.design_dir.as_ref() {
        let _ = copy_data_files(dd, &[&sim_dir, &sim_dir.join("rtl"), &sim_dir.join("post")]);
    }
    let mut written: Vec<(String, PathBuf)> = Vec::new();
    for (name, content) in &req.files {
        let Some(rel) = safe_rel_path(name) else {
            log(format!("Skipped file with an unsafe name: {}", name));
            continue;
        };
        let fp = sim_dir.join(&rel);
        if let Some(parent) = fp.parent() {
            let _ = fs::create_dir_all(parent);
        }
        let _ = fs::write(&fp, content.replace("\r\n", "\n"));
        written.push((name.clone(), fp));
    }

    match req.mode {
        SimMode::Vhdl => {
            let Some(ref ghdl) = tc.ghdl else {
                log("GHDL is not installed in the toolchain: VHDL simulation is not available.".into());
                finish(true, EXIT_REFUSED, None);
                return;
            };
            let mut vhdl_files: Vec<(String, PathBuf)> = written
                .iter()
                .filter(|(n, _)| {
                    let l = n.to_lowercase();
                    l.ends_with(".vhd") || l.ends_with(".vhdl")
                })
                .cloned()
                .collect();
            if vhdl_files.is_empty() {
                log("No .vhd/.vhdl files open to simulate.".into());
                finish(true, EXIT_REFUSED, None);
                return;
            }
            vhdl_files.sort_by_key(|(n, _)| is_tb_name(n) || n.to_lowercase().contains("tb"));
            let order = vhdl_file_order(vhdl_files.iter().map(|(_, path)| path));
            let vhdl_files: Vec<_> = order.into_iter().map(|i| vhdl_files[i].clone()).collect();
            let mut tb_ent = req.vhdl_top_tb.trim().to_string();
            if tb_ent.is_empty() {
                for (name, fp) in &vhdl_files {
                    if let Ok(txt) = fs::read_to_string(fp) {
                        let is_tb = name.to_lowercase().contains("tb");
                        for line in txt.lines() {
                            let tl = line.trim().to_lowercase();
                            if let Some(rest) = tl.strip_prefix("entity ") {
                                if let Some(ent) = rest.split_whitespace().next() {
                                    if is_tb || tb_ent.is_empty() {
                                        tb_ent = ent.to_string();
                                    }
                                }
                            }
                        }
                    }
                }
            }
            if !valid_identifier(&tb_ent) {
                log("Could not find the VHDL testbench entity: give its name.".into());
                finish(true, EXIT_REFUSED, None);
                return;
            }
            let stop = if req.vhdl_stop_time.trim().is_empty() {
                "10us".to_string()
            } else {
                req.vhdl_stop_time.trim().to_string()
            };
            if !crate::core::valid_ghdl_stop_time(&stop) {
                log(format!("Invalid VHDL stop time '{}'. Use a whole number and fs, ps, ns, us, ms, sec, min or hr, such as 10us.", stop));
                finish(true, EXIT_REFUSED, None);
                return;
            }
            let vcd_path = sim_dir.join("wave.vcd");
            log(format!("Simulation (GHDL, VHDL-2008): entity {}, stop time {}", tb_ent, stop));
            for (_, fp) in &vhdl_files {
                let mut c = tc.cmd(ghdl);
                c.current_dir(&sim_dir).args(["-a", "--std=08"]).arg(fp);
                match step(c, false) {
                    Ok(0) => {}
                    Ok(rc) => {
                        log("Simulation failed: VHDL analysis errors.".into());
                        finish(true, rc, None);
                        return;
                    }
                    Err(rc) => {
                        finish(true, rc, None);
                        return;
                    }
                }
            }
            let mut ce = tc.cmd(ghdl);
            ce.current_dir(&sim_dir).args(["-e", "--std=08", &tb_ent]);
            match step(ce, false) {
                Ok(0) => {}
                Ok(rc) => {
                    log("Simulation failed: VHDL elaboration errors.".into());
                    finish(true, rc, None);
                    return;
                }
                Err(rc) => {
                    finish(true, rc, None);
                    return;
                }
            }
            let mut cr = tc.cmd(ghdl);
            cr.current_dir(&sim_dir)
                .args(["-r", "--std=08", &tb_ent])
                .arg(format!("--vcd={}", vcd_path.display()))
                .arg(format!("--stop-time={}", stop));
            let rc = match step(cr, true) {
                Ok(rc) => rc,
                Err(rc) => {
                    finish(true, rc, None);
                    return;
                }
            };
            log(if rc == 0 {
                "Simulation finished.".to_string()
            } else {
                format!("Simulation ended with exit status {}.", rc)
            });
            finish(true, rc, find_vcd(&sim_dir, &vcd_path));
        }
        SimMode::Rtl | SimMode::PostPnr | SimMode::Both => {
            let (Some(iv), Some(vvp)) = (tc.iverilog.clone(), tc.vvp.clone()) else {
                log("Icarus Verilog (iverilog/vvp) is not installed in the toolchain.".into());
                finish(false, EXIT_REFUSED, None);
                return;
            };
            let user_tbs: Vec<PathBuf> = written
                .iter()
                .filter(|(n, _)| is_verilog_name(n) && is_tb_name(n))
                .map(|(_, p)| p.clone())
                .chain(req.custom_tb.iter().cloned())
                .collect();
            let rtl_files: Vec<PathBuf> = written
                .iter()
                .filter(|(n, _)| is_verilog_name(n) && !is_tb_name(n))
                .map(|(_, p)| p.clone())
                .collect();
            let self_check = !user_tbs.is_empty();
            let prefer_top = req
                .design_dir
                .as_ref()
                .map(|d| crate::core::parse_cfg(&d.join("design.cfg")))
                .and_then(|c| c.get("TOP").cloned())
                .unwrap_or_default();

            let mut kinds: Vec<&str> = Vec::new();
            match req.mode {
                SimMode::Rtl => kinds.push("rtl"),
                SimMode::PostPnr => kinds.push("post"),
                _ => {
                    kinds.push("rtl");
                    kinds.push("post");
                }
            }
            let mut final_rc = 0;
            let mut first_vcd: Option<PathBuf> = None;
            for kind in kinds {
                let work = sim_dir.join(kind);
                let _ = fs::create_dir_all(&work);
                let vcd_path = work.join("wave.vcd");
                let mut v_files: Vec<PathBuf> = Vec::new();
                let header_src: String;
                if kind == "post" {
                    let gv = req.build_dir.as_ref().map(|b| b.join("post_pnr.v"));
                    let Some(gv) = gv.filter(|p| p.is_file()) else {
                        log("No post-route netlist yet: run Build & Verify first, then simulate post-route.".into());
                        final_rc = final_rc.max(EXIT_REFUSED);
                        continue;
                    };
                    header_src = fs::read_to_string(&gv).unwrap_or_default();
                    v_files.push(gv);
                } else {
                    if rtl_files.is_empty() {
                        log("No Verilog/SystemVerilog files open to simulate.".into());
                        final_rc = final_rc.max(EXIT_REFUSED);
                        continue;
                    }
                    header_src = rtl_files
                        .iter()
                        .filter_map(|p| fs::read_to_string(p).ok())
                        .collect::<Vec<_>>()
                        .join("\n");
                    v_files.extend(rtl_files.iter().cloned());
                }
                let label = if kind == "post" { "post-route netlist" } else { "RTL" };
                if self_check {
                    v_files.extend(user_tbs.iter().cloned());
                    let has_dump = user_tbs
                        .iter()
                        .filter_map(|p| fs::read_to_string(p).ok())
                        .any(|t| t.contains("$dumpfile"));
                    if !has_dump {
                        let dump_p = work.join("__vcd_dump.v");
                        let _ = fs::write(
                            &dump_p,
                            format!(
                                "module __fpgaflow_vcd_dump;\n  initial begin\n    $dumpfile(\"{}\");\n    $dumpvars(0);\n  end\nendmodule\n",
                                verilog_str(&vcd_path)
                            ),
                        );
                        v_files.push(dump_p);
                    }
                    log(format!("Simulation (Icarus Verilog): {} with your testbench", label));
                } else {
                    let mods = parse_verilog_modules(&header_src);
                    let Some((top, why)) = pick_top_module(&mods, &prefer_top) else {
                        log("No module found to simulate.".into());
                        final_rc = final_rc.max(EXIT_REFUSED);
                        continue;
                    };
                    if let Some(wide) = top.ports.iter().find(|p| p.width > MAX_AUTO_TB_PORT_WIDTH) {
                        log(format!(
                            "Cannot generate automatic stimulus for port '{}' ({} bits exceeds the {}-bit limit). Provide a testbench instead.",
                            wide.name, wide.width, MAX_AUTO_TB_PORT_WIDTH
                        ));
                        final_rc = final_rc.max(EXIT_REFUSED);
                        continue;
                    }
                    let (tb, notes) = generate_quick_rtl_tb(top, &vcd_path, AUTO_TB_CYCLES);
                    let tb_p = work.join("__auto_tb.v");
                    let _ = fs::write(&tb_p, tb);
                    v_files.push(tb_p);
                    log(format!(
                        "Simulation (Icarus Verilog): {} of module {}, generated stimulus (pseudo-random inputs, no self-checks)",
                        label, top.name
                    ));
                    if let Some(w) = why {
                        log(format!("Note: {}", w));
                    }
                    for n in notes {
                        log(format!("Note: {}", n));
                    }
                }
                let exe = work.join("sim.vvp");
                let mut cc = tc.cmd(&iv);
                cc.current_dir(&work)
                    .arg("-g2012")
                    .arg(format!("-I{}", sim_dir.display()))
                    .arg(format!("-I{}", req.root.join("lib").join("fw").display()));
                if let Some(ref dd) = req.design_dir {
                    cc.arg(format!("-I{}", dd.display()));
                }
                cc.arg("-o").arg(&exe);
                if header_src.contains("SB_MAC16") {
                    if let Err(e) = primitives::attach_mac(&mut cc, tc, &work) {
                        log(format!("Simulation ({kind}) could not load the iCE40 model: {e}"));
                        final_rc = final_rc.max(1);
                        continue;
                    }
                }
                if let Err(e) = primitives::attach(&mut cc, &work, &header_src) {
                    log(format!("Simulation ({}) could not load primitive models: {}", label, e));
                    final_rc = final_rc.max(1);
                    continue;
                }
                for f in &v_files {
                    cc.arg(f);
                }
                match step(cc, false) {
                    Ok(0) => {}
                    Ok(rc) => {
                        log(format!("Simulation ({}) failed: the sources do not compile.", label));
                        final_rc = final_rc.max(rc.max(1));
                        continue;
                    }
                    Err(rc) => {
                        finish(self_check, rc, None);
                        return;
                    }
                }
                let mut cr = tc.cmd(&vvp);
                cr.current_dir(&work).arg("-n").arg(&exe);
                let rc = match step(cr, true) {
                    Ok(rc) => rc,
                    Err(rc) => {
                        finish(self_check, rc, find_vcd(&work, &vcd_path));
                        return;
                    }
                };
                if rc == 0 {
                    log(format!("Simulation ({}) finished.", label));
                } else {
                    log(format!("Simulation ({}) ended with exit status {}.", label, rc));
                    final_rc = final_rc.max(rc);
                }
                let vcd = find_vcd(&work, &vcd_path);
                if first_vcd.is_none() {
                    first_vcd = vcd;
                } else if let Some(v) = vcd {
                    log(format!("Waveform ({}): {}", label, v.display()));
                }
            }
            finish(self_check, final_rc, first_vcd);
        }
    }
}

// =========================================================================
// Verilog module-header parser (for generated testbenches)
// =========================================================================

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PortDir {
    Input,
    Output,
    Inout,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HdlPort {
    pub name: String,
    pub dir: PortDir,
    pub width: usize,
}

#[derive(Clone, Debug, Default)]
pub struct HdlModule {
    pub name: String,
    pub ports: Vec<HdlPort>,
    /// Module types this module instantiates (candidates; filter by known module names).
    pub instantiates: Vec<String>,
    /// Things the parser could not settle (e.g. a width it could not evaluate).
    pub notes: Vec<String>,
}

#[derive(Clone, Debug, PartialEq)]
enum Tok {
    Id(String),
    Num(String),
    Str,
    Sym(char),
}

const VERILOG_KEYWORDS: &[&str] = &[
    "module", "macromodule", "endmodule", "input", "output", "inout", "wire", "reg", "logic", "tri",
    "var", "signed", "unsigned", "assign", "always", "always_ff", "always_comb", "always_latch",
    "initial", "begin", "end", "if", "else", "for", "while", "case", "casez", "casex", "endcase",
    "default", "function", "endfunction", "task", "endtask", "generate", "endgenerate", "genvar",
    "integer", "parameter", "localparam", "posedge", "negedge", "or", "and", "not", "return",
    "typedef", "enum", "struct", "packed", "import", "export", "bit", "byte", "int", "real", "time",
    "defparam", "specify", "endspecify", "forever", "repeat", "fork", "join", "disable", "wait",
    "automatic", "const", "supply0", "supply1", "string", "unique", "priority", "do",
];

pub(crate) fn is_keyword(s: &str) -> bool {
    VERILOG_KEYWORDS.contains(&s)
}

/// Removes comments, `(* attributes *)` and preprocessor lines; returns the text and simple
/// `define values.
fn strip_verilog(src: &str) -> (String, HashMap<String, String>) {
    let mut out = String::with_capacity(src.len());
    let b: Vec<char> = src.chars().collect();
    let mut i = 0;
    while i < b.len() {
        let c = b[i];
        let next = b.get(i + 1).copied();
        if c == '/' && next == Some('/') {
            while i < b.len() && b[i] != '\n' {
                i += 1;
            }
        } else if c == '/' && next == Some('*') {
            i += 2;
            while i + 1 < b.len() && !(b[i] == '*' && b[i + 1] == '/') {
                if b[i] == '\n' {
                    out.push('\n');
                }
                i += 1;
            }
            i += 2;
        } else if c == '(' && next == Some('*') && b.get(i + 2) != Some(&')') {
            i += 2;
            while i + 1 < b.len() && !(b[i] == '*' && b[i + 1] == ')') {
                i += 1;
            }
            i += 2;
        } else if c == '"' {
            out.push(c);
            i += 1;
            while i < b.len() && b[i] != '"' && b[i] != '\n' {
                if b[i] == '\\' {
                    i += 1;
                }
                i += 1;
            }
            out.push('"');
            i += 1;
        } else {
            out.push(c);
            i += 1;
        }
    }
    let mut defines = HashMap::new();
    let mut text = String::with_capacity(out.len());
    for line in out.lines() {
        let t = line.trim_start();
        if let Some(rest) = t.strip_prefix('`') {
            let word: String = rest.chars().take_while(|c| c.is_ascii_alphanumeric() || *c == '_').collect();
            if matches!(
                word.as_str(),
                "define" | "include" | "timescale" | "default_nettype" | "ifdef" | "ifndef" | "else"
                    | "elsif" | "endif" | "undef" | "resetall" | "celldefine" | "endcelldefine"
                    | "pragma" | "line" | "unconnected_drive" | "nounconnected_drive"
            ) {
                if word == "define" {
                    let mut it = rest[word.len()..].trim().splitn(2, char::is_whitespace);
                    if let Some(name) = it.next() {
                        if !name.contains('(') {
                            defines.insert(name.to_string(), it.next().unwrap_or("").trim().to_string());
                        }
                    }
                }
                text.push('\n');
                continue;
            }
        }
        text.push_str(line);
        text.push('\n');
    }
    (text, defines)
}

fn tokenize_verilog(text: &str) -> Vec<Tok> {
    let b: Vec<char> = text.chars().collect();
    let mut toks = Vec::new();
    let mut i = 0;
    while i < b.len() {
        let c = b[i];
        if c.is_whitespace() {
            i += 1;
        } else if c == '"' {
            i += 1;
            while i < b.len() && b[i] != '"' {
                i += 1;
            }
            i += 1;
            toks.push(Tok::Str);
        } else if c.is_ascii_alphabetic() || c == '_' || c == '$' || c == '`' {
            let s = i;
            i += 1;
            while i < b.len() && (b[i].is_ascii_alphanumeric() || b[i] == '_' || b[i] == '$') {
                i += 1;
            }
            toks.push(Tok::Id(b[s..i].iter().collect()));
        } else if c == '\\' {
            let s = i;
            while i < b.len() && !b[i].is_whitespace() {
                i += 1;
            }
            toks.push(Tok::Id(b[s..i].iter().collect()));
        } else if c.is_ascii_digit() || (c == '\'' && i + 1 < b.len() && b[i + 1].is_ascii_alphanumeric()) {
            let s = i;
            while i < b.len() && (b[i].is_ascii_alphanumeric() || b[i] == '_' || b[i] == '\'' || b[i] == '.') {
                i += 1;
            }
            toks.push(Tok::Num(b[s..i].iter().collect()));
        } else {
            toks.push(Tok::Sym(c));
            i += 1;
        }
    }
    toks
}

fn parse_verilog_number(s: &str) -> Option<i64> {
    let s = s.replace('_', "");
    if let Some(q) = s.find('\'') {
        let rest = s[q + 1..].trim_start_matches(['s', 'S']);
        let (base, digits) = rest.split_at(1.min(rest.len()));
        let radix = match base.to_ascii_lowercase().as_str() {
            "b" => 2,
            "o" => 8,
            "d" => 10,
            "h" => 16,
            _ => return None,
        };
        i64::from_str_radix(digits, radix).ok()
    } else {
        s.parse::<i64>().ok()
    }
}

/// Maximum expression nesting depth (parentheses, unary ops, `$clog2`) in `ConstEval`.
const MAX_CONST_EXPR_DEPTH: usize = 64;
/// Maximum bus width for automatic stimulus generation in `generate_quick_rtl_tb`.
pub const MAX_AUTO_TB_PORT_WIDTH: usize = 65_536;

/// Evaluates a constant expression: numbers, parameters, `defines, + - * / % ( ) and $clog2.
struct ConstEval<'a> {
    params: &'a HashMap<String, Vec<Tok>>,
    defines: &'a HashMap<String, String>,
    depth: usize,
}

impl ConstEval<'_> {
    fn eval(&self, toks: &[Tok]) -> Option<i64> {
        self.eval_nested(toks, 0)
    }
    fn eval_nested(&self, toks: &[Tok], nest: usize) -> Option<i64> {
        if self.depth > 16 || nest > MAX_CONST_EXPR_DEPTH {
            return None;
        }
        let mut pos = 0;
        let v = self.expr(toks, &mut pos, nest)?;
        (pos == toks.len()).then_some(v)
    }
    fn expr(&self, t: &[Tok], p: &mut usize, nest: usize) -> Option<i64> {
        if nest > MAX_CONST_EXPR_DEPTH {
            return None;
        }
        let mut v = self.term(t, p, nest)?;
        while let Some(Tok::Sym(op)) = t.get(*p) {
            match op {
                '+' => {
                    *p += 1;
                    v = v.checked_add(self.term(t, p, nest)?)?;
                }
                '-' => {
                    *p += 1;
                    v = v.checked_sub(self.term(t, p, nest)?)?;
                }
                _ => break,
            }
        }
        Some(v)
    }
    fn term(&self, t: &[Tok], p: &mut usize, nest: usize) -> Option<i64> {
        if nest > MAX_CONST_EXPR_DEPTH {
            return None;
        }
        let mut v = self.factor(t, p, nest)?;
        while let Some(Tok::Sym(op)) = t.get(*p) {
            match op {
                '*' => {
                    *p += 1;
                    v = v.checked_mul(self.factor(t, p, nest)?)?;
                }
                '/' => {
                    *p += 1;
                    v = v.checked_div(self.factor(t, p, nest)?)?;
                }
                '%' => {
                    *p += 1;
                    v = v.checked_rem(self.factor(t, p, nest)?)?;
                }
                _ => break,
            }
        }
        Some(v)
    }
    fn factor(&self, t: &[Tok], p: &mut usize, nest: usize) -> Option<i64> {
        if nest > MAX_CONST_EXPR_DEPTH {
            return None;
        }
        match t.get(*p)? {
            Tok::Num(n) => {
                *p += 1;
                parse_verilog_number(n)
            }
            Tok::Sym('(') => {
                *p += 1;
                let v = self.expr(t, p, nest + 1)?;
                if t.get(*p) != Some(&Tok::Sym(')')) {
                    return None;
                }
                *p += 1;
                Some(v)
            }
            Tok::Sym('-') => {
                *p += 1;
                self.factor(t, p, nest + 1)?.checked_neg()
            }
            Tok::Sym('+') => {
                *p += 1;
                self.factor(t, p, nest + 1)
            }
            Tok::Id(id) if id == "$clog2" => {
                *p += 1;
                if t.get(*p) != Some(&Tok::Sym('(')) {
                    return None;
                }
                *p += 1;
                let v = self.expr(t, p, nest + 1)?;
                if t.get(*p) != Some(&Tok::Sym(')')) {
                    return None;
                }
                *p += 1;
                if v <= 1 {
                    Some(0)
                } else {
                    Some((64 - ((v as u64) - 1).leading_zeros()) as i64)
                }
            }
            Tok::Id(id) => {
                *p += 1;
                let sub = ConstEval {
                    params: self.params,
                    defines: self.defines,
                    depth: self.depth + 1,
                };
                if let Some(name) = id.strip_prefix('`') {
                    let body = self.defines.get(name)?;
                    sub.eval_nested(&tokenize_verilog(body), nest + 1)
                } else {
                    sub.eval_nested(self.params.get(id)?, nest + 1)
                }
            }
            _ => None,
        }
    }
}

/// Splits tokens at depth-0 occurrences of `sep`.
fn split_top(toks: &[Tok], sep: char) -> Vec<&[Tok]> {
    let mut out = Vec::new();
    let mut depth = 0i32;
    let mut start = 0;
    for (i, t) in toks.iter().enumerate() {
        match t {
            Tok::Sym('(') | Tok::Sym('[') | Tok::Sym('{') => depth += 1,
            Tok::Sym(')') | Tok::Sym(']') | Tok::Sym('}') => depth -= 1,
            Tok::Sym(c) if *c == sep && depth == 0 => {
                out.push(&toks[start..i]);
                start = i + 1;
            }
            _ => {}
        }
    }
    out.push(&toks[start..]);
    out
}

/// Index just past the bracket matching the opener at `open`.
fn matching(toks: &[Tok], open: usize) -> usize {
    let (o, c) = match toks.get(open) {
        Some(Tok::Sym('(')) => ('(', ')'),
        Some(Tok::Sym('[')) => ('[', ']'),
        Some(Tok::Sym('{')) => ('{', '}'),
        _ => return open + 1,
    };
    let mut depth = 0;
    for (i, t) in toks.iter().enumerate().skip(open) {
        if *t == Tok::Sym(o) {
            depth += 1;
        } else if *t == Tok::Sym(c) {
            depth -= 1;
            if depth == 0 {
                return i + 1;
            }
        }
    }
    toks.len()
}

fn tok_text(toks: &[Tok]) -> String {
    toks.iter()
        .map(|t| match t {
            Tok::Id(s) | Tok::Num(s) => s.clone(),
            Tok::Str => "\"..\"".into(),
            Tok::Sym(c) => c.to_string(),
        })
        .collect::<Vec<_>>()
        .join("")
}

/// Parameters `NAME = expr` of a list (module #( ... ) or a body declaration).
fn collect_params(items: &[&[Tok]], params: &mut HashMap<String, Vec<Tok>>) {
    for item in items {
        let Some(eq) = item.iter().position(|t| *t == Tok::Sym('=')) else { continue };
        if let Some(Tok::Id(name)) = item[..eq].iter().rev().find(|t| matches!(t, Tok::Id(_))) {
            if !is_keyword(name) {
                params.insert(name.clone(), item[eq + 1..].to_vec());
            }
        }
    }
}

/// Reads a declaration head: type keywords and packed ranges. Returns (tokens consumed, width or
/// None if a range could not be evaluated, range text).
fn decl_width(t: &[Tok], ev: &ConstEval) -> (usize, Option<usize>, String) {
    let mut i = 0;
    let mut width: Option<usize> = Some(1);
    let mut rtext = String::new();
    let mut ranged = false;
    loop {
        match t.get(i) {
            Some(Tok::Id(k))
                if matches!(
                    k.as_str(),
                    "wire" | "reg" | "logic" | "tri" | "var" | "signed" | "unsigned" | "bit" | "wand" | "wor"
                ) =>
            {
                i += 1
            }
            Some(Tok::Id(k)) if k == "integer" || k == "int" => {
                width = Some(32);
                i += 1;
            }
            Some(Tok::Sym('[')) => {
                let end = matching(t, i);
                let inner = &t[i + 1..end.saturating_sub(1).max(i + 1)];
                rtext.push_str(&tok_text(&t[i..end.min(t.len())]));
                let parts = split_top(inner, ':');
                let w = if parts.len() == 2 {
                    match (ev.eval(parts[0]), ev.eval(parts[1])) {
                        (Some(a), Some(b)) => a
                            .abs_diff(b)
                            .checked_add(1)
                            .and_then(|n| usize::try_from(n).ok()),
                        _ => None,
                    }
                } else if parts.len() == 1 {
                    // [N] (SystemVerilog size)
                    ev.eval(parts[0]).and_then(|n| usize::try_from(n.max(1)).ok())
                } else {
                    None
                };
                width = match (if ranged { width } else { Some(1) }, w) {
                    (Some(a), Some(b)) => a.checked_mul(b),
                    _ => None,
                };
                ranged = true;
                i = end;
            }
            _ => break,
        }
    }
    (i, width, rtext)
}

fn dir_of(t: Option<&Tok>) -> Option<PortDir> {
    match t {
        Some(Tok::Id(k)) if k == "input" => Some(PortDir::Input),
        Some(Tok::Id(k)) if k == "output" => Some(PortDir::Output),
        Some(Tok::Id(k)) if k == "inout" => Some(PortDir::Inout),
        _ => None,
    }
}

/// Parses every module of a Verilog/SystemVerilog source: names, ports (ANSI and non-ANSI),
/// widths (parameters evaluated where possible) and instantiated module types.
pub fn parse_verilog_modules(src: &str) -> Vec<HdlModule> {
    let (text, defines) = strip_verilog(src);
    let toks = tokenize_verilog(&text);
    let mut mods = Vec::new();
    let mut i = 0;
    while i < toks.len() {
        let is_mod = matches!(&toks[i], Tok::Id(k) if k == "module" || k == "macromodule");
        if !is_mod {
            i += 1;
            continue;
        }
        i += 1;
        // optional lifetime keyword
        if matches!(toks.get(i), Some(Tok::Id(k)) if k == "automatic" || k == "static") {
            i += 1;
        }
        let Some(Tok::Id(name)) = toks.get(i).cloned() else { continue };
        i += 1;
        let mut m = HdlModule {
            name: name.clone(),
            ..Default::default()
        };
        let mut params: HashMap<String, Vec<Tok>> = HashMap::new();
        // package imports in the header
        while matches!(toks.get(i), Some(Tok::Id(k)) if k == "import") {
            while i < toks.len() && toks[i] != Tok::Sym(';') {
                i += 1;
            }
            i += 1;
        }
        if toks.get(i) == Some(&Tok::Sym('#')) && toks.get(i + 1) == Some(&Tok::Sym('(')) {
            let end = matching(&toks, i + 1);
            let inner = &toks[i + 2..end.saturating_sub(1).max(i + 2)];
            collect_params(&split_top(inner, ','), &mut params);
            i = end;
        }
        let mut port_items: Vec<Vec<Tok>> = Vec::new();
        if toks.get(i) == Some(&Tok::Sym('(')) {
            let end = matching(&toks, i);
            let inner = &toks[i + 1..end.saturating_sub(1).max(i + 1)];
            port_items = split_top(inner, ',').into_iter().map(|s| s.to_vec()).collect();
            i = end;
        }
        // module body
        let body_start = i;
        let mut j = i;
        while j < toks.len() && !matches!(&toks[j], Tok::Id(k) if k == "endmodule") {
            j += 1;
        }
        let body = &toks[body_start..j.min(toks.len())];
        i = j + 1;

        // body parameters first, so header widths can use them
        {
            let mut k = 0;
            while k < body.len() {
                if matches!(&body[k], Tok::Id(w) if w == "parameter" || w == "localparam") {
                    let s = k + 1;
                    let mut e = s;
                    while e < body.len() && body[e] != Tok::Sym(';') {
                        e += 1;
                    }
                    collect_params(&split_top(&body[s..e], ','), &mut params);
                    k = e;
                }
                k += 1;
            }
        }
        let ev = ConstEval {
            params: &params,
            defines: &defines,
            depth: 0,
        };

        // ---- header port list
        let mut ansi_dir: Option<PortDir> = None;
        let mut ansi_width: Option<usize> = Some(1);
        let mut ansi_rtext = String::new();
        let mut order: Vec<String> = Vec::new();
        let mut ports: Vec<HdlPort> = Vec::new();
        let mut width_notes: Vec<String> = Vec::new();
        for item in &port_items {
            if item.is_empty() {
                continue;
            }
            let mut k = 0;
            if let Some(d) = dir_of(item.first()) {
                ansi_dir = Some(d);
                k = 1;
                let (n, w, rt) = decl_width(&item[k..], &ev);
                k += n;
                ansi_width = w;
                ansi_rtext = rt;
            } else if ansi_dir.is_some() && matches!(item.first(), Some(Tok::Sym('['))) {
                let (n, w, rt) = decl_width(item, &ev);
                k = n;
                ansi_width = w;
                ansi_rtext = rt;
            }
            // interface ports (bus.modport name) are not supported
            if matches!(item.get(k + 1), Some(Tok::Sym('.'))) && ansi_dir.is_none() {
                m.notes.push(format!("port '{}' is an interface port: not connected", tok_text(item)));
                continue;
            }
            let Some(Tok::Id(pn)) = item[k..].iter().find(|t| matches!(t, Tok::Id(x) if !is_keyword(x))) else {
                continue;
            };
            match ansi_dir {
                Some(d) => {
                    if ansi_width.is_none() {
                        width_notes.push(format!(
                            "width {} of port '{}' could not be evaluated: assumed 1 bit",
                            ansi_rtext, pn
                        ));
                    }
                    ports.push(HdlPort {
                        name: pn.clone(),
                        dir: d,
                        width: ansi_width.unwrap_or(1),
                    })
                }
                None => order.push(pn.clone()),
            }
        }

        // ---- body: non-ANSI declarations, net widths, instantiations
        let mut decl_dirs: HashMap<String, (PortDir, Option<usize>, String)> = HashMap::new();
        let mut net_widths: HashMap<String, Option<usize>> = HashMap::new();
        let mut k = 0;
        let mut stmt_start = true;
        while k < body.len() {
            let t = &body[k];
            if let Tok::Id(w) = t {
                if w == "function" || w == "task" {
                    let endw = if w == "function" { "endfunction" } else { "endtask" };
                    while k < body.len() && !matches!(&body[k], Tok::Id(x) if x == endw) {
                        k += 1;
                    }
                    k += 1;
                    stmt_start = true;
                    continue;
                }
            }
            if stmt_start {
                if let Some(d) = dir_of(Some(t)) {
                    let (n, wd, rt) = decl_width(&body[k + 1..], &ev);
                    let mut e = k + 1 + n;
                    let s = e;
                    while e < body.len() && body[e] != Tok::Sym(';') {
                        e += 1;
                    }
                    for part in split_top(&body[s..e], ',') {
                        if let Some(Tok::Id(pn)) = part.first() {
                            decl_dirs.insert(pn.clone(), (d, wd, rt.clone()));
                        }
                    }
                    k = e + 1;
                    stmt_start = true;
                    continue;
                }
                if matches!(t, Tok::Id(w) if w == "wire" || w == "reg" || w == "logic") {
                    let (n, wd, _) = decl_width(&body[k..], &ev);
                    let mut e = k + n;
                    let s = e;
                    while e < body.len() && body[e] != Tok::Sym(';') {
                        e += 1;
                    }
                    if n > 1 || wd != Some(1) {
                        for part in split_top(&body[s..e], ',') {
                            if let Some(Tok::Id(pn)) = part.first() {
                                net_widths.insert(pn.clone(), wd);
                            }
                        }
                    }
                    k = e + 1;
                    stmt_start = true;
                    continue;
                }
                // instantiation: Type [#(...)] name [range] (
                if let Tok::Id(ty) = t {
                    if !is_keyword(ty) && !ty.starts_with('$') && !ty.starts_with('`') {
                        let mut q = k + 1;
                        if body.get(q) == Some(&Tok::Sym('#')) {
                            q = if body.get(q + 1) == Some(&Tok::Sym('(')) {
                                matching(body, q + 1)
                            } else {
                                q + 2
                            };
                        }
                        if let Some(Tok::Id(inst)) = body.get(q) {
                            if !is_keyword(inst) {
                                let mut r = q + 1;
                                if body.get(r) == Some(&Tok::Sym('[')) {
                                    r = matching(body, r);
                                }
                                if body.get(r) == Some(&Tok::Sym('(')) && !m.instantiates.contains(ty) {
                                    m.instantiates.push(ty.clone());
                                }
                            }
                        }
                    }
                }
            }
            if matches!(t, Tok::Id(w) if w == "begin") && body.get(k + 1) == Some(&Tok::Sym(':')) {
                k += 3;
                stmt_start = true;
                continue;
            }
            stmt_start = matches!(t, Tok::Sym(';'))
                || matches!(t, Tok::Id(w) if matches!(w.as_str(), "begin" | "end" | "else" | "generate" | "endgenerate" | "endcase"))
                || matches!(t, Tok::Sym(')')) && !matches!(body.get(k + 1), Some(Tok::Sym(';')));
            k += 1;
        }

        for pn in &order {
            match decl_dirs.get(pn) {
                Some((d, wd, rt)) => {
                    let mut w = *wd;
                    if w == Some(1) && rt.is_empty() {
                        if let Some(nw) = net_widths.get(pn) {
                            w = *nw;
                        }
                    }
                    if w.is_none() {
                        width_notes.push(format!("width {} of port '{}' could not be evaluated: assumed 1 bit", rt, pn));
                    }
                    ports.push(HdlPort {
                        name: pn.clone(),
                        dir: *d,
                        width: w.unwrap_or(1),
                    });
                }
                None => m
                    .notes
                    .push(format!("port '{}' has no input/output declaration: not connected", pn)),
            }
        }
        // ANSI output reg widths given only on a later reg line are rare; keep the header's.
        m.notes.extend(width_notes);
        m.ports = ports;
        mods.push(m);
    }
    mods
}

/// The top module: `prefer` when it exists, else the one no other module instantiates. Returns the
/// module and a note when the choice was not obvious.
pub fn pick_top_module<'a>(mods: &'a [HdlModule], prefer: &str) -> Option<(&'a HdlModule, Option<String>)> {
    if !prefer.is_empty() {
        if let Some(m) = mods.iter().find(|m| m.name == prefer) {
            return Some((m, None));
        }
    }
    let names: HashSet<&str> = mods.iter().map(|m| m.name.as_str()).collect();
    let used: HashSet<&str> = mods
        .iter()
        .flat_map(|m| m.instantiates.iter().map(|s| s.as_str()))
        .filter(|s| names.contains(s))
        .collect();
    let roots: Vec<&HdlModule> = mods.iter().filter(|m| !used.contains(m.name.as_str())).collect();
    match roots.len() {
        0 => mods.last().map(|m| (m, Some(format!("modules instantiate each other: simulating {}", m.name)))),
        1 => Some((roots[0], None)),
        _ => {
            // the root with the deepest use of other modules, ties to the last defined
            let best = roots
                .iter()
                .enumerate()
                .max_by_key(|(i, m)| (m.instantiates.iter().filter(|s| names.contains(s.as_str())).count(), *i))
                .map(|(_, m)| *m)?;
            let all: Vec<&str> = roots.iter().map(|m| m.name.as_str()).collect();
            Some((
                best,
                Some(format!("several top-level modules ({}): simulating {}", all.join(", "), best.name)),
            ))
        }
    }
}

/// Whether a port name clearly means a reset; Some(true) = active high.
pub fn reset_polarity(name: &str) -> Option<bool> {
    const BASES: [&str; 6] = ["rst", "reset", "arst", "areset", "srst", "sreset"];
    let l = name.to_ascii_lowercase();
    let mut s = l.as_str();
    for p in ["i_", "sys_"] {
        if let Some(r) = s.strip_prefix(p) {
            s = r;
            break;
        }
    }
    if let Some(r) = s.strip_suffix("_i") {
        s = r;
    }
    if BASES.contains(&s) {
        return Some(true);
    }
    for suf in ["_n", "_b", "n", "b", "_l"] {
        if let Some(r) = s.strip_suffix(suf) {
            if BASES.contains(&r) {
                return Some(false);
            }
        }
    }
    if let Some(r) = s.strip_prefix('n') {
        if BASES.contains(&r) {
            return Some(false);
        }
    }
    None
}

/// Whether a 1-bit input name looks like a clock.
pub fn is_clock_name(name: &str) -> bool {
    let l = name.to_ascii_lowercase();
    let core = l.trim_start_matches("i_").trim_end_matches("_i");
    matches!(core, "clk" | "clock" | "sys_clk" | "sysclk" | "clk_in" | "clkin" | "pclk" | "hclk" | "aclk")
        || core.starts_with("clk")
        || core.ends_with("_clk")
        || core.ends_with("_clock")
}

pub const AUTO_TB_CYCLES: u32 = 256;

/// A stimulus-only testbench for `m`: clock, reset held active for a few cycles, pseudo-random
/// inputs, every port connected. It has no expected values, so it never reports PASS.
pub fn generate_quick_rtl_tb(m: &HdlModule, vcd_path: &Path, cycles: u32) -> (String, Vec<String>) {
    let mut notes = m.notes.clone();
    let clk = m
        .ports
        .iter()
        .find(|p| p.dir == PortDir::Input && p.width == 1 && is_clock_name(&p.name))
        .map(|p| p.name.clone());
    let resets: Vec<(String, bool)> = m
        .ports
        .iter()
        .filter(|p| p.dir == PortDir::Input && p.width == 1 && Some(&p.name) != clk.as_ref())
        .filter_map(|p| reset_polarity(&p.name).map(|hi| (p.name.clone(), hi)))
        .collect();
    if clk.is_none() {
        notes.push("no clock input found: inputs change every 10 ns".into());
    }
    let mut s = String::from("`timescale 1ns/1ps\nmodule __auto_tb;\n");
    for p in &m.ports {
        let rng = format!("[{}:0] ", p.width.saturating_sub(1));
        match p.dir {
            PortDir::Input => {
                let init = resets
                    .iter()
                    .find(|(n, _)| *n == p.name)
                    .map(|(_, hi)| if *hi { "1'b1" } else { "1'b0" })
                    .unwrap_or("0");
                s.push_str(&format!("  reg {}{} = {};\n", rng, p.name, init));
            }
            PortDir::Output | PortDir::Inout => s.push_str(&format!("  wire {}{};\n", rng, p.name)),
        }
    }
    s.push_str("  integer __cyc;\n  integer __seed = 1;\n");
    let conns: Vec<String> = m.ports.iter().map(|p| format!("    .{0}({0})", p.name)).collect();
    s.push_str(&format!("  {} dut (\n{}\n  );\n", m.name, conns.join(",\n")));
    if let Some(ref c) = clk {
        s.push_str(&format!("  always #5 {0} = ~{0};\n", c));
    }
    s.push_str(&format!(
        "  initial begin\n    $dumpfile(\"{}\");\n    $dumpvars(0, __auto_tb);\n    for (__cyc = 0; __cyc < {}; __cyc = __cyc + 1) begin\n",
        verilog_str(vcd_path),
        cycles
    ));
    match clk {
        Some(ref c) => s.push_str(&format!("      @(negedge {});\n", c)),
        None => s.push_str("      #10;\n"),
    }
    for (r, hi) in &resets {
        s.push_str(&format!("      if (__cyc == 4) {} = {};\n", r, if *hi { "1'b0" } else { "1'b1" }));
    }
    for p in m.ports.iter().filter(|p| p.dir == PortDir::Input) {
        if Some(&p.name) == clk.as_ref() || resets.iter().any(|(n, _)| *n == p.name) {
            continue;
        }
        if p.width > MAX_AUTO_TB_PORT_WIDTH {
            notes.push(format!(
                "input port {} ({} bits) exceeds the {}-bit automatic stimulus limit; tied to 0",
                p.name, p.width, MAX_AUTO_TB_PORT_WIDTH
            ));
            s.push_str(&format!("      {} = 0;\n", p.name));
            continue;
        }
        let words = p.width.div_ceil(32).max(1);
        let rnd = vec!["$random(__seed)"; words].join(", ");
        s.push_str(&format!("      {} = {{{}}};\n", p.name, rnd));
    }
    s.push_str(&format!(
        "    end\n    $display(\"SIM DONE: {} cycles (stimulus only, no self-checks)\");\n    $finish;\n  end\nendmodule\n",
        cycles
    ));
    if m.ports.iter().any(|p| p.dir == PortDir::Inout) {
        notes.push("inout ports are connected but not driven".into());
    }
    (s, notes)
}

// =========================================================================
// Device, part and package resolution (mirrors bin/fpgaflow)
// =========================================================================

/// Finds a device row by exact name or alias, else by the longest device name or alias that starts
/// the given part number (LCMXO2-1200HC-6TG144C is LCMXO2-1200). Returns the row and the rest of
/// the part number.
pub fn resolve_device<'a>(rows: &'a [DeviceRow], name: &str) -> Result<(&'a DeviceRow, String), String> {
    let n = name.trim().to_lowercase();
    if n.is_empty() {
        return Err("no device given (`fpgaflow devices` lists them)".into());
    }
    for d in rows {
        if d.device.eq_ignore_ascii_case(&n) || d.aliases.iter().any(|a| a.eq_ignore_ascii_case(&n)) {
            return Ok((d, String::new()));
        }
    }
    if n.starts_with("gw") {
        if let Some(found) = gowin::device(rows, name.trim())? {
            return Ok(found);
        }
    }
    let mut best: Option<(&DeviceRow, usize)> = None;
    for d in rows {
        // These catalogs use exact model names and explicit aliases. A suffix
        // must never silently turn an unknown part into a supported one.
        if matches!(d.flow.as_str(), "synth" | "open" | "cyclonev" | "gatemate") {
            continue;
        }
        for k in std::iter::once(&d.device).chain(d.aliases.iter()) {
            let kl = k.to_lowercase();
            if kl.is_empty() || !n.starts_with(&kl) {
                continue;
            }
            let next_is_digit = n[kl.len()..].chars().next().map(|c| c.is_ascii_digit()).unwrap_or(false);
            if !next_is_digit && best.map(|(_, l)| kl.len() > l).unwrap_or(true) {
                best = Some((d, kl.len()));
            }
        }
    }
    if let Some((d, l)) = best {
        return Ok((d, name.trim()[l..].to_string()));
    }
    let near: Vec<&str> = rows
        .iter()
        .filter(|d| {
            d.device.to_lowercase().contains(&n)
                || d.family.to_lowercase().contains(&n)
                || d.aliases.iter().any(|a| a.to_lowercase().contains(&n))
        })
        .map(|d| d.device.as_str())
        .take(12)
        .collect();
    Err(format!(
        "unknown device '{}'{}. `fpgaflow devices` lists them all",
        name.trim(),
        if near.is_empty() {
            String::new()
        } else {
            format!(": do you mean {}?", near.join(", "))
        }
    ))
}

/// Package families a Lattice ordering code stands for (BG256 is CABGA256, ...).
fn pkg_families(code_letters: &str) -> &'static [&'static str] {
    match code_letters {
        "TG" => &["TQFP"],
        "BG" => &["CABGA"],
        "MG" => &["CSBGA", "CSFBGA"],
        "SG" | "QN" => &["QFN"],
        "FT" | "FTG" => &["FTBGA"],
        "FG" => &["FPBGA"],
        "UWG" | "UTG" | "JM" | "JMG" => &["WLCSP"],
        "UMG" => &["UCBGA"],
        _ => &[],
    }
}

fn split_alpha_num(s: &str) -> Option<(String, String)> {
    let letters: String = s.chars().take_while(|c| c.is_ascii_alphabetic()).collect();
    let digits: String = s[letters.len()..].chars().take_while(|c| c.is_ascii_digit()).collect();
    if letters.is_empty() || digits.is_empty() {
        return None;
    }
    Some((letters, digits))
}

/// The device's package named by an ordering code (BG256 -> CABGA256).
pub fn package_from_code(dev: &DeviceRow, code: &str) -> Option<String> {
    let (letters, digits) = split_alpha_num(&code.to_uppercase())?;
    if letters.len() + digits.len() != code.len() {
        return None;
    }
    let fams = pkg_families(&letters);
    dev.packages
        .iter()
        .find(|p| {
            let pu = p.to_uppercase();
            pu.ends_with(&digits)
                && pu.len() > digits.len()
                && fams.contains(&pu[..pu.len() - digits.len()].trim_end_matches(|c: char| c.is_ascii_digit()))
                && pu[..pu.len() - digits.len()].chars().all(|c| c.is_ascii_alphabetic())
        })
        .cloned()
}

/// A user's package name for this device: a listed package (any case) or an ordering code.
pub fn normalize_package(dev: &DeviceRow, given: &str) -> Option<String> {
    let g = given.trim();
    if g.is_empty() {
        return None;
    }
    if let Some(p) = dev.packages.iter().find(|p| p.eq_ignore_ascii_case(g)) {
        return Some(p.clone());
    }
    if dev.device == "iCE40LP384" && g.eq_ignore_ascii_case("SG32") {
        return dev.packages.iter().find(|p| p.as_str() == "qn32").cloned();
    }
    package_from_code(dev, g)
}

fn valid_packages(dev: &DeviceRow) -> String {
    dev.packages.join(", ")
}

/// Where a build is placed: the part number nextpnr gets, the package and the speed grade.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PartChoice {
    pub part: String,
    pub package: String,
    pub speed: String,
    /// Said to the user when the tool chose for them.
    pub message: Option<String>,
}

/// Catalog lookup distinguishes untimed builds from pin-only entries.
#[derive(Clone, Debug)]
pub struct CatalogPart {
    pub code: String,
    pub package: String,
    pub speed: String,
    pub buildable: bool,
    pub untimed: bool,
}

pub fn catalog_part(dev: &DeviceRow, rest: &str) -> Result<Option<CatalogPart>, String> {
    if rest.is_empty() {
        return Ok(None);
    }
    if dev.flow == "gowin" {
        let p = gowin::parts()
            .find(|p| p.model == dev.device && p.code.eq_ignore_ascii_case(rest))
            .ok_or_else(|| format!("Unknown order code for {}", dev.device))?;
        return Ok(Some(CatalogPart {
            code: format!("{}:{}", p.model, p.code),
            package: p.package.into(),
            speed: p.speed.into(),
            buildable: p.supported(),
            untimed: p.untimed(),
        }));
    }
    if crate::core::is_series7(&dev.flow) || lattice_parts::supports(&dev.flow) {
        let p = resolve_part(dev, rest, &format!("{}{rest}", dev.device), "", "", None)?;
        return Ok(Some(CatalogPart {
            code: p.part.to_ascii_uppercase(),
            package: p.package,
            speed: p.speed,
            buildable: true,
            untimed: false,
        }));
    }
    Ok(None)
}

/// Same tab-separated offline pin reference in Studio and the CLI.
pub fn catalog_pins(dev: &DeviceRow, package: &str) -> Result<String, String> {
    use std::fmt::Write;
    let mut table = String::new();
    if dev.flow == "machxo2" {
        table = lattice_parts::pin_table(&dev.device, package);
    } else if dev.flow == "cyclonev" {
        table.push_str("pin\tfunction\n");
        for (pin, role) in cyclonev_pins(&dev.device, package)? {
            writeln!(table, "{pin}\t{role}").unwrap();
        }
    } else if dev.flow == "gatemate" {
        table.push_str("pin\tfunction\n");
        for (pin, role) in gatemate_pins(&dev.device, package)? {
            writeln!(table, "{pin}\t{role}").unwrap();
        }
    } else if dev.flow == "gowin" {
        for p in gowin::pins(&dev.device, package) {
            if table.is_empty() {
                table.push_str("pin\tbank\tsite\tfunctions\treserved\n");
            }
            writeln!(table, "{}\t{}\t{}\t{}\t{}", p.name, p.bank, p.site, p.functions, p.reserved()).unwrap();
        }
    } else if crate::core::is_series7(&dev.flow) {
        for (bank, pins) in crate::core::artix_io_banks(&dev.device, package) {
            if table.is_empty() {
                table.push_str("pin\tbank\n");
            }
            for pin in pins.split(',') {
                writeln!(table, "{pin}\t{bank}").unwrap();
            }
        }
    }
    if table.is_empty() {
        return Err(format!("Unknown package for {}. Choose from {}", dev.device, dev.packages.join(", ")));
    }
    Ok(table)
}

/// Resolves part, package and speed for a device row. `rest` is what follows the device name in
/// the part number the user gave (`given`); `parts` is nextpnr's part list (MachXO2/3/3D and
/// Nexus), None when nextpnr cannot list them.
pub fn resolve_part(
    dev: &DeviceRow,
    rest: &str,
    given: &str,
    package: &str,
    speed: &str,
    parts: Option<&[String]>,
) -> Result<PartChoice, String> {
    let user_pkg = if package.trim().is_empty() {
        None
    } else {
        Some(normalize_package(dev, package).ok_or_else(|| {
            format!(
                "{} has no package '{}'. Valid packages: {}",
                dev.device,
                package.trim(),
                valid_packages(dev)
            )
        })?)
    };
    match dev.flow.as_str() {
        "artix7" | "spartan7" | "kintex7" | "zynq7" => artix7::resolve(dev, rest, user_pkg, speed),
        "cyclonev" => cyclonev::resolve(dev, rest, speed),
        "gatemate" => {
            if !matches!(dev.device.as_str(),"CCGM1A1"|"CCGM1A2") || !rest.is_empty() || !speed.trim().is_empty() {
                return Err("GateMate requires CCGM1A1 or CCGM1A2, FBGA324 and no speed suffix.".into());
            }
            Ok(PartChoice{part:dev.device.clone(),package:"FBGA324".into(),speed:String::new(),message:None})
        }
        "gowin" => gowin::resolve(dev, rest, user_pkg, speed),
        "ice40" => lattice_parts::resolve_ice40(dev, rest, given, user_pkg),
        "ecp5" | "machxo2" | "nexus" => lattice_parts::resolve(dev, rest, given, user_pkg, speed.trim(), parts),
        other => Err(format!("{}: no flow for '{}'", dev.device, other)),
    }
}

/// nextpnr's part list (`--list-devices`), None when this nextpnr has no such option.
pub fn list_nextpnr_parts(tc: &NativeToolchain, pnr_exe: &Path) -> Option<Vec<String>> {
    let mut c = tc.standalone_cmd(pnr_exe);
    c.arg("--list-devices");
    let o = run_quiet(c, None, Some(Duration::from_secs(30)));
    let parts: Vec<String> = o
        .output
        .lines()
        .filter(|l| l.starts_with(char::is_whitespace))
        .map(|l| l.trim())
        .filter(|l| l.starts_with('L') && l.chars().all(|c| c.is_ascii_alphanumeric() || c == '-'))
        .map(|l| l.to_string())
        .collect();
    (!parts.is_empty()).then_some(parts)
}

// =========================================================================
// Full native build: synthesis, place & route, bitstream, timing, simulation check, formal check
// =========================================================================

enum Stop {
    Refused(String),
    Cancelled,
    BuildFailed(Box<BuildReport>, String),
}

struct Ctx<'a, R: Fn()> {
    tx: &'a Sender<BuildEvent>,
    repaint: &'a R,
    cancel: &'a AtomicBool,
}

impl<R: Fn()> Ctx<'_, R> {
    fn log(&self, s: impl Into<String>) {
        let _ = self.tx.send(BuildEvent::Log(s.into()));
        (self.repaint)();
    }
    fn stage(&self, s: &str) {
        let _ = self.tx.send(BuildEvent::Stage(s.into()));
        (self.repaint)();
    }
    fn cancelled(&self) -> bool {
        self.cancel.load(Ordering::Relaxed)
    }
    /// Runs a tool quietly; a cancel aborts the build.
    fn run(&self, cmd: Command, timeout: Option<Duration>) -> Result<ProcOutcome, Stop> {
        let o = run_quiet(cmd, Some(self.cancel), timeout);
        if o.end == ProcEnd::Cancelled {
            return Err(Stop::Cancelled);
        }
        Ok(o)
    }
}

fn env_secs(name: &str, default: u64) -> Duration {
    Duration::from_secs(
        std::env::var(name)
            .ok()
            .and_then(|v| v.trim().parse::<u64>().ok())
            .filter(|v| *v > 0)
            .unwrap_or(default),
    )
}

fn human_size(n: u64) -> String {
    if n >= 1024 * 1024 {
        format!("{:.1} MB", n as f64 / (1024.0 * 1024.0))
    } else if n >= 1024 {
        format!("{:.1} KB", n as f64 / 1024.0)
    } else {
        format!("{} bytes", n)
    }
}

fn error_lines(text: &str, max: usize) -> Vec<String> {
    let mut seen = HashSet::new();
    text.lines()
        .map(str::trim)
        .filter(|l| l.starts_with("ERROR") || l.contains("ERROR:") || l.starts_with("Error") || l.contains("error:"))
        .filter(|l| seen.insert(l.to_string()))
        .take(max)
        .map(|l| l.to_string())
        .collect()
}

pub fn run_native_build(
    tc: &NativeToolchain,
    devices: &[DeviceRow],
    req: BuildRequest,
    tx: Sender<BuildEvent>,
    repaint: impl Fn() + Send + 'static,
    cancel_flag: Arc<AtomicBool>,
    child_slot: Arc<Mutex<Option<Child>>>,
) {
    // Every tool is polled through `run_proc`, which watches `cancel_flag` and kills the running
    // process tree (all parallel seeds included); `child_slot` is therefore never needed here.
    let _ = child_slot;
    let t_start = Instant::now();
    let ctx = Ctx {
        tx: &tx,
        repaint: &repaint,
        cancel: &cancel_flag,
    };
    match build_pipeline(tc, devices, &req, &ctx, t_start) {
        Ok(rep) => {
            let code = rep.exit_code();
            let _ = tx.send(BuildEvent::Done(code, Some(rep)));
        }
        Err(Stop::Refused(msg)) => {
            ctx.log(format!("Error: {}", msg));
            ctx.log("Nothing was built.");
            let _ = tx.send(BuildEvent::Done(EXIT_REFUSED, None));
        }
        Err(Stop::Cancelled) => {
            ctx.log("Build cancelled.");
            let _ = tx.send(BuildEvent::Done(EXIT_CANCELLED, None));
        }
        Err(Stop::BuildFailed(mut rep, why)) => {
            rep.elapsed_s = t_start.elapsed().as_secs_f64();
            let _ = write_flow_json(&rep);
            ctx.log(format!("Result: FAILED ({})", why));
            let _ = tx.send(BuildEvent::Done(EXIT_BUILD_FAILED, Some(*rep)));
        }
    }
    repaint();
}

struct Sources {
    hdl_v: Vec<PathBuf>,
    hdl_vhd: Vec<PathBuf>,
    cons: Vec<(String, PathBuf)>,
}

fn classify_source(rel: &Path, abs: PathBuf, s: &mut Sources) {
    let low = rel.to_string_lossy().to_lowercase();
    let ext = low.rsplit('.').next().unwrap_or("").to_string();
    if is_tb_name(&low) && matches!(ext.as_str(), "v" | "sv" | "vhd" | "vhdl") {
        return;
    }
    match ext.as_str() {
        "v" | "sv" => s.hdl_v.push(abs),
        "vhd" | "vhdl" => s.hdl_vhd.push(abs),
        "pcf" | "lpf" | "pdc" | "sdc" | "xdc" | "cst" | "ccf" | "qsf" => s.cons.push((ext, abs)),
        _ => {}
    }
}

/// Extensions of memory initialisation files ($readmemh/$readmemb, VHDL file reads).
const DATA_EXTS: &[&str] = &["hex", "mem", "mif", "dat", "init", "coe"];

/// Whether `SRCS` in design.cfg can name this file. Icarus loads a .vpi file as a program, whatever is in it.
fn is_hdl_name(name: &str) -> bool {
    let ext = name.rsplit_once('.').map(|(_, ext)| ext.to_ascii_lowercase()).unwrap_or_default();
    matches!(
        ext.as_str(),
        "v" | "sv" | "vh" | "svh" | "vp" | "svp" | "vm" | "vo" | "vlg" | "vlog" | "verilog" | "inc" | "vhd" | "vhdl"
    )
}

fn is_data_file(name: &str) -> bool {
    let l = name.to_lowercase();
    DATA_EXTS.iter().any(|e| l.ends_with(&format!(".{}", e)))
}

/// Copies the memory initialisation files (.hex, .mem, ...) of a design directory into each of
/// `dests`, keeping their paths relative to the design directory: Yosys, GHDL, Icarus and vvp
/// open `$readmemh("x.hex")` relative to their working directory, which is a run directory.
/// Looks three levels deep and skips build output and hidden directories. Returns the number of
/// files found.
pub fn copy_data_files(design_dir: &Path, dests: &[&Path]) -> usize {
    fn walk(dir: &Path, rel: &Path, depth: usize, out: &mut Vec<(PathBuf, PathBuf)>) {
        let Ok(rd) = fs::read_dir(dir) else { return };
        for e in rd.flatten() {
            let p = e.path();
            let name = e.file_name().to_string_lossy().to_string();
            if p.is_dir() {
                let l = name.to_lowercase();
                if depth < 3 && !name.starts_with('.') && !matches!(l.as_str(), "build" | "target" | "node_modules") {
                    walk(&p, &rel.join(&name), depth + 1, out);
                }
            } else if is_data_file(&name)
                && fs::metadata(&p).map(|m| m.len() <= 64 * 1024 * 1024).unwrap_or(false)
            {
                out.push((p, rel.join(&name)));
            }
        }
    }
    let mut found = Vec::new();
    walk(design_dir, Path::new(""), 0, &mut found);
    for (src, rel) in &found {
        for d in dests {
            let dst = d.join(rel);
            if let Some(parent) = dst.parent() {
                let _ = fs::create_dir_all(parent);
            }
            let _ = fs::copy(src, &dst);
        }
    }
    found.len()
}

fn stage_extra_constraints(
    extra: &[(String, String)],
    src_dir: &Path,
    staging: &mut reuse::Staging,
    s: &mut Sources,
) -> Result<(), Stop> {
    for (idx, (name, content)) in extra.iter().enumerate() {
        let rel = safe_rel_path(name).ok_or_else(|| {
            Stop::Refused(format!(
                "constraint file name '{}' is not allowed (absolute paths, '..' and quote characters are refused)",
                name
            ))
        })?;
        let base = rel.file_name().unwrap_or_default().to_string_lossy();
        let candidate = src_dir.join(&*base);
        let fp = if candidate.exists() {
            src_dir.join(format!("extra_{idx}_{base}"))
        } else {
            candidate
        };
        staging
            .write(&fp, content.replace("\r\n", "\n").as_bytes())
            .map_err(|e| Stop::Refused(format!("cannot write {}: {}", fp.display(), e)))?;
        classify_source(&rel, fp, s);
    }
    Ok(())
}

/// Returns true when building `dir` actually synthesizes at least one VHDL source file,
/// matching [`gather_sources`]'s exact `SRCS` and non-testbench selection rules.
pub fn project_needs_vhdl_synth(dir: &Path) -> bool {
    let cfg = crate::core::parse_cfg(&dir.join("design.cfg"));
    let srcs: Vec<String> = cfg
        .get("SRCS")
        .map(|v| v.split_whitespace().map(|x| x.to_string()).collect())
        .unwrap_or_default();
    if !srcs.is_empty() {
        return srcs.iter().any(|src| {
            let low = src.to_ascii_lowercase();
            low.ends_with(".vhd") || low.ends_with(".vhdl")
        });
    }
    let Ok(rd) = fs::read_dir(dir) else {
        return false;
    };
    rd.flatten().any(|e| {
        let p = e.path();
        if !p.is_file() {
            return false;
        }
        let low = e.file_name().to_string_lossy().to_ascii_lowercase();
        (low.ends_with(".vhd") || low.ends_with(".vhdl")) && !is_tb_name(&low)
    })
}

fn gather_sources(
    req: &BuildRequest, cfg: &HashMap<String, String>, src_dir: &Path, staging: &mut reuse::Staging,
) -> Result<Sources, Stop> {
    let mut s = Sources {
        hdl_v: Vec::new(),
        hdl_vhd: Vec::new(),
        cons: Vec::new(),
    };
    if !req.custom_files.is_empty() {
        for (name, content) in &req.custom_files {
            let rel = safe_rel_path(name).ok_or_else(|| {
                Stop::Refused(format!(
                    "file name '{}' is not allowed (absolute paths, '..' and quote characters are refused)",
                    name
                ))
            })?;
            let fp = src_dir.join(&rel);
            if let Some(parent) = fp.parent() {
                let _ = fs::create_dir_all(parent);
            }
            staging.write(&fp, content.replace("\r\n", "\n").as_bytes())
                .map_err(|e| Stop::Refused(format!("cannot write {}: {}", fp.display(), e)))?;
            classify_source(&rel, fp, &mut s);
        }
        stage_extra_constraints(&req.extra_constraints, src_dir, staging, &mut s)?;
        return Ok(s);
    }
    let Some(ddir) = req.design_dir.as_ref() else {
        return Err(Stop::Refused("no design directory and no source files given".into()));
    };
    if !ddir.is_dir() {
        return Err(Stop::Refused(format!("{} is not a directory", ddir.display())));
    }
    let mut copy_in = |orig: &Path| -> Result<PathBuf, Stop> {
        let name = orig.file_name().unwrap_or_default();
        if !quotable(&name.to_string_lossy()) {
            return Err(Stop::Refused(format!("Rename {name:?}: a quote or a control character in a file name breaks the tool scripts")));
        }
        let dst = src_dir.join(name);
        staging.copy(orig, &dst).map_err(|e| Stop::Refused(format!("cannot copy {}: {}", orig.display(), e)))?;
        Ok(dst)
    };
    let srcs: Vec<String> = cfg
        .get("SRCS")
        .map(|v| v.split_whitespace().map(|x| x.to_string()).collect())
        .unwrap_or_default();
    if srcs.is_empty() {
        // no SRCS in design.cfg: every HDL file of the directory that is not a testbench
        if let Ok(rd) = fs::read_dir(ddir) {
            let mut files: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_file()).collect();
            files.sort();
            for p in files {
                let n = p.file_name().unwrap_or_default().to_string_lossy().to_string();
                let l = n.to_lowercase();
                if (l.ends_with(".v") || l.ends_with(".sv") || l.ends_with(".vhd") || l.ends_with(".vhdl")) && !is_tb_name(&l) {
                    let dst = copy_in(&p)?;
                    classify_source(Path::new(&n), dst, &mut s);
                }
            }
        }
    } else {
        for src in &srcs {
            let orig = project_file(ddir, src).map_err(|why| Stop::Refused(format!("design.cfg lists {src:?}. {why}")))?;
            if !is_hdl_name(src) {
                return Err(Stop::Refused(format!(
                    "design.cfg lists {src:?}, which is not an HDL file. The name must end in .v, .sv, .vh, .vhd or similar"
                )));
            }
            if !orig.is_file() {
                return Err(Stop::Refused(format!(
                    "design.cfg lists {} but {} does not exist",
                    src,
                    orig.display()
                )));
            }
            let dst = copy_in(&orig)?;
            let low = src.to_lowercase();
            if low.ends_with(".vhd") || low.ends_with(".vhdl") {
                s.hdl_vhd.push(dst);
            } else {
                s.hdl_v.push(dst);
            }
        }
    }
    if let Ok(rd) = fs::read_dir(ddir) {
        for e in rd.flatten() {
            let p = e.path();
            if !p.is_file() {
                continue;
            }
            let n = p.file_name().unwrap_or_default().to_string_lossy().to_lowercase();
            let ext = n.rsplit('.').next().unwrap_or("").to_string();
            if matches!(ext.as_str(), "vh" | "svh" | "inc") {
                let _ = copy_in(&p);
            } else if matches!(ext.as_str(), "pcf" | "lpf" | "pdc" | "sdc" | "xdc" | "cst" | "ccf" | "qsf") {
                let dst = copy_in(&p)?;
                s.cons.push((ext, dst));
            }
        }
    }
    stage_extra_constraints(&req.extra_constraints, src_dir, staging, &mut s)?;
    Ok(s)
}

/// The constraint files of a build. `native` is the text of those in the format of the chip.
#[derive(Default)]
struct ReadConstraints {
    merged: ParsedConstraints,
    native: String,
    /// Pin files of another family. They stay in a project after a change of the chip.
    ignored: Vec<String>,
}

/// A trial build chooses its pins itself, so it takes none from a file for another family. `exact` families accept
/// no other format at all.
fn read_constraints(files: &[(String, PathBuf)], native_ext: &str, exact: bool, trial: bool, family: &str) -> Result<ReadConstraints, String> {
    let mut read = ReadConstraints::default();
    for (ext, path) in files {
        let foreign = if exact { ext != native_ext } else { matches!(ext.as_str(), "xdc" | "cst" | "ccf" | "qsf") };
        let ignore_pins = trial && ext != native_ext && ext != "sdc";
        if foreign && !ignore_pins {
            return Err(format!("{} is not a {native_ext} constraint file for {family}", path.display()));
        }
        let text = fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
        let parsed = parse_constraints_text(ext, &text);
        if ignore_pins {
            if !parsed.pins.is_empty() {
                read.ignored.push(path.file_name().unwrap_or_default().to_string_lossy().into_owned());
            }
        } else {
            if ext == native_ext {
                read.native.push_str(&text);
                read.native.push('\n');
            }
            read.merged.pins.extend(parsed.pins);
            read.merged.io_types.extend(parsed.io_types);
        }
        read.merged.clocks.extend(parsed.clocks);
    }
    if exact {
        read.merged = parse_constraints_text(native_ext, &read.native);
        if !read.merged.notes.is_empty() {
            return Err(read.merged.notes.join("\n"));
        }
    }
    Ok(read)
}

/// `read_verilog` arguments, quoted, relative to the build directory.
fn yosys_file_list(out_dir: &Path, files: &[PathBuf]) -> String {
    files
        .iter()
        .map(|p| {
            let rel = p.strip_prefix(out_dir).unwrap_or(p);
            format!("\"{}\"", fwd(rel))
        })
        .collect::<Vec<_>>()
        .join(" ")
}

// Yosys expands the Windows temp path into an unquoted abc9 command. Use the
// directory's existing short alias for synthesis only, leaving Studio's paths intact.
#[cfg(windows)]
pub(crate) fn synthesis_temp_alias(path: &Path) -> Option<PathBuf> {
    use std::os::windows::ffi::{OsStrExt, OsStringExt};
    if !path.to_string_lossy().contains(char::is_whitespace) {
        return None;
    }
    #[link(name = "kernel32")]
    extern "system" {
        fn GetShortPathNameW(long: *const u16, short: *mut u16, capacity: u32) -> u32;
    }
    let long: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    let mut buf = vec![0u16; 32768];
    // SAFETY: long is NUL-terminated, and buf is writable for the advertised number of UTF-16 units.
    let n = unsafe { GetShortPathNameW(long.as_ptr(), buf.as_mut_ptr(), buf.len() as u32) } as usize;
    if n == 0 || n >= buf.len() {
        return None;
    }
    let alias = PathBuf::from(std::ffi::OsString::from_wide(&buf[..n]));
    (!alias.to_string_lossy().contains(char::is_whitespace)).then_some(alias)
}

struct SeedOut {
    seed: u32,
    end: ProcEnd,
    secs: f64,
    mhz: Option<f64>,
    timer: Option<(f64, String)>,
    out: PathBuf,
    json: PathBuf,
    log: PathBuf,
}

fn define_startup<R: Fn()>(netlist: &mut Value, top_name: &str, synth_json: &Path, ctx: &Ctx<'_, R>) -> Result<(), Stop> {
    let updated = netlist.get_mut("modules")
        .and_then(|m| m.get_mut(top_name))
        .map(distributed_ram::define_startup).unwrap_or(0);
    if updated != 0 {
        let bytes = serde_json::to_vec(netlist).map_err(|e| Stop::Refused(e.to_string()))?;
        fs::write(synth_json, bytes).map_err(|e| Stop::Refused(format!("Cannot write synth.json: {e}")))?;
        ctx.log(format!("Synthesis: initialized {updated} unspecified distributed RAM bits to the device packer's default of zero."));
    }
    Ok(())
}

fn vhdl_file_order<'a>(files: impl IntoIterator<Item = &'a PathBuf>) -> Vec<usize> {
    let texts: Vec<_> = files.into_iter().map(|path| fs::read_to_string(path).unwrap_or_default()).collect();
    crate::core::vhdl_order(&texts.iter().map(String::as_str).collect::<Vec<_>>())
}

/// Converts VHDL sources to one Verilog file. Finds the top entity if `top` is empty. Returns
/// nothing after logging the errors if GHDL rejects the sources.
fn convert_vhdl<R: Fn()>(
    tc: &NativeToolchain, ctx: &Ctx<'_, R>, files: &[PathBuf], src_dir: &Path, top: &mut String,
) -> Result<Option<PathBuf>, Stop> {
    let Some(ghdl) = &tc.ghdl else {
        return Err(Stop::Refused("VHDL sources need GHDL, which is not installed in the toolchain".into()));
    };
    if top.is_empty() {
        for vf in files {
            if let Ok(txt) = fs::read_to_string(vf) {
                let mut words = txt.lines()
                    .flat_map(|line| line.split("--").next().unwrap_or_default().split_whitespace());
                while let Some(word) = words.next() {
                    if !word.eq_ignore_ascii_case("entity") {
                        continue;
                    }
                    let mut declaration = words.clone();
                    if let (Some(name), Some(keyword)) = (declaration.next(), declaration.next()) {
                        if keyword.eq_ignore_ascii_case("is") && valid_identifier(name) {
                            *top = name.to_string();
                        }
                    }
                }
            }
        }
    }
    if !valid_identifier(top) {
        return Err(Stop::Refused("VHDL: cannot tell the top entity; give the top name".into()));
    }
    ctx.log(format!("VHDL to Verilog (GHDL): entity {top}"));
    let mut gc = tc.cmd(ghdl);
    gc.current_dir(src_dir).args(["--synth", "--std=08", "--out=verilog"]);
    gc.args(vhdl_file_order(files).into_iter().map(|i| &files[i]));
    gc.args(["-e", top.as_str()]);
    let gv = src_dir.join("ghdl_synth.v");
    let gf = fs::File::create(&gv).map_err(|e| Stop::Refused(format!("cannot write {}: {}", gv.display(), e)))?;
    let o = run_proc_stdout_to(gc, gf, Some(ctx.cancel), None);
    if o.end == ProcEnd::Cancelled {
        return Err(Stop::Cancelled);
    }
    if !o.success() {
        for l in o.output.lines().filter(|l| !l.trim().is_empty()).take(8) {
            ctx.log(format!("  {}", l));
        }
        return Ok(None);
    }
    // VHDL identifiers ignore case. GHDL preserves the entity declaration's
    // spelling for its Verilog module, which Yosys looks up case-sensitively.
    let generated = fs::File::open(&gv)
        .map_err(|e| Stop::Refused(format!("cannot read {}: {e}", gv.display())))?;
    for line in BufReader::new(generated).lines().map_while(Result::ok) {
        let mut tokens = line.split_whitespace();
        if tokens.next() == Some("module") {
            if let Some(name) = tokens.next().filter(|name| name.eq_ignore_ascii_case(top)) {
                *top = name.to_string();
                break;
            }
        }
    }
    Ok(Some(gv))
}

// ABC9's sequential check of its own result does not finish on a design with the system core.
// Without -dff it uses the combinational check, for about 6% more LUTs.
fn ice40_mapping(sources: &[PathBuf]) -> &'static str {
    let system = sources.iter().any(|f| f.file_name().is_some_and(|n| n == "ff_system_core.v"));
    if system { "-abc9" } else { "-abc9 -dff" }
}

/// ABC9 stops with an internal error if a register always drives a bidirectional pin that is also another output.
/// Returns the script without the optimization across registers, which avoids it.
fn ice40_retry(script: &str, log: &str) -> Option<String> {
    let known = ["`!aig_map.count(", "Visited AIG node more than once"].iter().any(|error| log.contains(error));
    (known && script.contains("-abc9 -dff")).then(|| script.replace("-abc9 -dff", "-abc9"))
}

fn read_verilog_command(out_dir: &Path, files: &[PathBuf]) -> String {
    let sv = files.iter().any(|p| p.to_string_lossy().to_lowercase().ends_with(".sv"));
    format!("read_verilog {}-Isrc -Ifw {}", if sv { "-sv " } else { "" }, yosys_file_list(out_dir, files))
}

fn build_pipeline<R: Fn()>(
    tc: &NativeToolchain,
    devices: &[DeviceRow],
    req: &BuildRequest,
    ctx: &Ctx<'_, R>,
    t_start: Instant,
) -> Result<BuildReport, Stop> {
    // ---- 1. what to build, and on what
    let cfg = req
        .design_dir
        .as_ref()
        .map(|d| crate::core::parse_cfg(&d.join("design.cfg")))
        .unwrap_or_default();
    let cfg_top = if req.top.trim().is_empty() {
        cfg.get("TOP").cloned().unwrap_or_default()
    } else {
        req.top.trim().to_string()
    };
    if !cfg_top.is_empty() && !valid_identifier(&cfg_top) {
        return Err(Stop::Refused(format!(
            "top module name '{}' is not a valid identifier (letters, digits, _ and $; not starting with a digit)",
            cfg_top
        )));
    }
    let given = if req.device.trim().is_empty() {
        cfg.get("DEVICE").cloned().unwrap_or_default()
    } else {
        req.device.trim().to_string()
    };
    let (dev, rest) = resolve_device(devices, &given).map_err(Stop::Refused)?;
    let dev = dev.clone();
    if let Some(tool) = vendor::Backend::native_for_device(&dev) {
        return Err(Stop::Refused(format!("{} supports {} via 'fpgaflow build --native'. See 'fpgaflow help bitstream'.", dev.device, tool.name())));
    }
    if dev.flow == "synth" {
        if let Some(tool) = vendor::Backend::for_device(&dev) {
            return Err(Stop::Refused(format!(
                "{} uses {} for external implementation. Use 'fpgaflow help bitstream' or 'fpgaflow synth' for a netlist.",
                dev.device, tool.name()
            )));
        }
        return Err(Stop::Refused(format!(
            "{} supports synthesis only. Use `fpgaflow synth --device {} <sources>` for a mapped netlist.",
            dev.device, dev.device
        )));
    }
    if dev.status == "blocked" {
        return Err(Stop::Refused(format!(
            "{} ({}) is blocked: {}",
            dev.device, dev.family, dev.blocked_on
        )));
    }
    if let Some(fam) = cfg.get("FAMILY").filter(|_| req.device.trim().is_empty()) {
        if !fam.is_empty() && *fam != dev.flow {
            return Err(Stop::Refused(format!(
                "design.cfg: FAMILY={} but DEVICE={} is {}",
                fam, given, dev.family
            )));
        }
    }
    let flow = dev.flow.clone();
    let fast = req.objective == crate::core::Objective::FastBuild;
    let xc7_fast = fast && crate::core::is_series7(&flow);
    let gowin_fast = fast && flow == "gowin";
    let gowin_area = gowin_fast || (flow == "gowin" && req.objective == crate::core::Objective::MinimumArea);
    if !req.objective.supported_on(&flow) {
        let reason = if fast {
            "Fast build requires a Xilinx 7-series or Gowin device."
        } else if flow == "gowin" {
            "Gowin supports Performance, Minimum area or Fast build."
        } else {
            "This optimization objective requires ECP5 or 7-series. Choose Performance for other families."
        };
        return Err(Stop::Refused(reason.into()));
    }
    if !matches!(flow.as_str(), "ice40" | "ecp5" | "machxo2" | "nexus" | "gowin" | "gatemate" | "cyclonev") && !crate::core::is_series7(&flow) {
        return Err(Stop::Refused(format!("{} has no build flow", dev.device)));
    }
    scope_build::check_request(req, &flow)?;
    if let Some(fam) = crate::chipdb::Family::from_flow(&flow) {
        if tc.db_location(fam).is_none() {
            return Err(Stop::Refused(format!(
                "the {} chip database is not installed. Install it in Settings > Chip databases, or run `fpgaflow db install {}`",
                fam.label(),
                fam.id()
            )));
        }
    }
    let Some(synth_exe) = tc.synth.clone() else {
        return Err(Stop::Refused("Yosys (fpgaflow-synth) is not installed in the toolchain".into()));
    };
    let xc7 = if crate::core::is_series7(&flow) {
        let package = if req.package.is_empty() { cfg.get("PACKAGE").map_or("", String::as_str) } else { &req.package };
        let speed = cfg.get("SPEED").map_or("", String::as_str);
        let part = resolve_part(&dev, &rest, &given, package, speed, None).map_err(Stop::Refused)?;
        Some(artix7::Tools::find(tc, &part).map_err(Stop::Refused)?)
    } else { None };
    let mut gw = (flow == "gowin").then(|| gowin::Tools::find(tc, &dev.die))
        .transpose().map_err(Stop::Refused)?;
    let cv = (flow == "cyclonev").then(|| cyclonev::router(&tc.root)).transpose().map_err(Stop::Refused)?;
    if cv.is_some() && (req.auto_pins || req.allow_unconstrained) {
        return Err(Stop::Refused("Cyclone V previews require explicit QSF pins.".into()));
    }
    let gm = (flow == "gatemate").then(|| gatemate::Tools::find(tc, &dev.device))
        .transpose().map_err(Stop::Refused)?;
    if gm.is_some() && (req.auto_pins || req.allow_unconstrained) {
        return Err(Stop::Refused("GateMate requires explicit CCF pins.".into()));
    }
    let Some(pnr_exe) = xc7.as_ref().map(|tools| &tools.pnr)
        .or(cv.as_ref())
        .or_else(|| gm.as_ref().map(|tools| &tools.pnr))
        .or_else(|| gw.as_ref().map(|tools| &tools.pnr))
        .or_else(|| tc.pnr_for(&flow)).cloned() else {
        return Err(Stop::Refused(format!(
            "nextpnr for {} is not installed in the toolchain (`fpgaflow doctor`)",
            dev.family
        )));
    };
    let pack_exe = match flow.as_str() {
        "artix7" | "spartan7" | "kintex7" | "zynq7" => xc7.as_ref().map(|tools| tools.pack.clone()),
        "cyclonev" => cv.clone(), // Mistral emits the RBF during routing.
        "gatemate" => gm.as_ref().map(|tools| tools.pack.clone()),
        "gowin" => gw.as_ref().map(|tools| tools.pack.clone()),
        "ice40" => tc.pack_ice40.clone(),
        "nexus" => tc.pack_nexus.clone(),
        _ => tc.pack_ecp5.clone(),
    };
    let Some(pack_exe) = pack_exe else {
        return Err(Stop::Refused(format!(
            "the bitstream packer for {} is not installed in the toolchain (`fpgaflow doctor`)",
            dev.family
        )));
    };
    // A full order code overrides the previous project's package and grade.
    let new_part = ((lattice_parts::supports(&flow) && !rest.is_empty()) || flow == "cyclonev")
        && cfg.get("DEVICE").is_some_and(|old| !old.eq_ignore_ascii_case(&given));
    let package_in = if req.package.trim().is_empty() && !new_part {
        cfg.get("PACKAGE").cloned().unwrap_or_default()
    } else {
        req.package.trim().to_string()
    };
    let speed_in = if new_part { String::new() } else { cfg.get("SPEED").cloned().unwrap_or_default() };
    let system = system_build::prepare(tc, ctx, req, &cfg_top, &dev.device)?;
    let program = system.as_ref().map(|s| s.program.to_string());
    let image = match (&system, &req.design_dir) {
        (Some(_), Some(dir)) => Some(crate::system::Image::new(dir, req.no_program).map_err(Stop::Refused)?),
        _ => None,
    };
    // ---- 2. build directory and sources
    let base = native_run_root().map_err(|e| Stop::Refused(format!("Cannot create a build directory: {e}")))?;
    let (out_dir, src_dir, srcs, key, staging) = prepare_build(&base, || {
        let out_dir = create_run_dir(&base, "build").map_err(|e| Stop::Refused(format!("cannot create a build directory: {}", e)))?;
        let src_dir = out_dir.join("src");
        fs::create_dir_all(&src_dir).map_err(|e| Stop::Refused(format!("cannot create {}: {}", src_dir.display(), e)))?;

        let (srcs, key, staging) = reuse::prepare(tc, req, &dev, &cfg, &out_dir, |staging| {
            let srcs = gather_sources(req, &cfg, &src_dir, staging)?;
            if let Some(dd) = req.design_dir.as_ref() {
                let n = copy_data_files(dd, &[&out_dir, &src_dir]);
                if n > 0 {
                    ctx.log(format!("Memory initialisation files: {} copied into the build directory", n));
                }
            }
            if let Some(idle) = system.as_ref().and_then(|s| s.idle.as_ref()) {
                system_build::place(idle, &[&out_dir, &src_dir])?;
            }
            Ok(srcs)
        })?;
        Ok::<_, Stop>((out_dir, src_dir, srcs, key, staging))
    })?;
    let reset_cycles = if req.no_check {
        CHECK_RESET_CYCLES
    } else {
        check_reset_cycles(cfg.get("CHECK_RST").map(String::as_str)).map_err(Stop::Refused)?
    };
    if ctx.cancelled() { return Err(Stop::Cancelled); }
    let restored = staging.finish(|| {
        key.as_ref().filter(|_| !req.force_rebuild)
            .and_then(|key| reuse::restore(key, &out_dir, t_start))
    });
    if ctx.cancelled() { return Err(Stop::Cancelled); }
    if let Some(mut hit) = restored {
        hit.program = program;
        hit.system = image;
        ctx.log(format!("Build directory: {}", out_dir.display()));
        ctx.log("Restored verified build. Requested seeds, winning placement and artifact checksums match.");
        ctx.log(format!("Result: VERIFIED ({:.2} MHz)", hit.fmax));
        return Ok(hit);
    }

    let parts = if flow == "machxo2" || flow == "nexus" {
        list_nextpnr_parts(tc, &pnr_exe)
    } else {
        None
    };
    let choice = resolve_part(&dev, &rest, &given, &package_in, &speed_in, parts.as_deref()).map_err(Stop::Refused)?;
    let pkg = choice.package.clone();
    let gowin_untimed = flow == "gowin" && gowin::untimed(&dev.device, &choice.part);
    let product_router = (flow == "gowin" && dev.die == "GW5A-25A")
        .then(|| gowin::Tools::product_router(tc, gowin_area, &dev.die, false))
        .flatten();
    let request_gw5_oreg = flow == "gowin" && dev.die == "GW5A-25A"
        && req.objective == crate::core::Objective::MinimumArea
        && match std::env::var("FPGAFLOW_GW5A_OUTPUT_REGISTERS").as_deref() {
            Ok("untimed") => true,
            Err(std::env::VarError::NotPresent) | Ok("off" | "") => false,
            _ => return Err(Stop::Refused("FPGAFLOW_GW5A_OUTPUT_REGISTERS accepts off or untimed.".into())),
        };
    if request_gw5_oreg && product_router.as_ref().and_then(|(_, router)| gowin::Tools::output_mode(router, true)).is_none() {
        return Err(Stop::Refused("GW5A output registers require the updated graph and area router. Run scripts/build_gowin_databases.py --die GW5A-25A and scripts/build_gowin_router.py --area.".into()));
    }
    let mut pnr_exe = match &gw {
        Some(tools) => tools.router(tc, &choice.speed, gowin_area, gowin_untimed).map_err(Stop::Refused)?,
        None => pnr_exe,
    };

    let mut notes: Vec<String> = Vec::new();
    let mut rep = BuildReport {
        out_dir: out_dir.clone(),
        part: choice.part.clone(),
        device: dev.device.clone(),
        package: pkg.clone(),
        target_mhz: req.freq,
        timing_state: "not run".into(),
        check_state: "not run".into(),
        formal_state: "not run".into(),
        program,
        system: image,
        ..Default::default()
    };

    let part_txt = if choice.part != dev.device { format!(", part {}", choice.part) } else { String::new() };
    ctx.log(format!(
        "Device: {} ({}), package {}{}, target {:.2} MHz",
        dev.device, dev.family, pkg, part_txt, req.freq
    ));
    if let Some(m) = &choice.message {
        ctx.log(m.clone());
        if (flow == "nexus" && choice.part.ends_with("ES2")) || lattice_parts::router_code(&choice.part) != choice.part {
            notes.push(m.clone());
        }
    }
    if let Some(note) = lattice_parts::capacity_note(&dev.device, &pkg) {
        ctx.log(&note);
        notes.push(note);
    }
    if gowin_untimed {
        let warning = format!("Untimed build for {}. No verified delay table. The target is for model comparisons only. Timing cannot be verified.", choice.part);
        ctx.log(&warning);
        notes.push(warning);
    }
    if dev.status == "untried" {
        ctx.log("Note: nothing has been run on this device here; the flow is that of a sibling device.");
        notes.push(format!("{} is untried here: the flow is that of a sibling device", dev.device));
    }
    ctx.log(format!("Build directory: {}", out_dir.display()));

    let mut hdl_v = srcs.hdl_v;
    let hdl_vhd = srcs.hdl_vhd;
    let cons_files = srcs.cons;
    if hdl_v.is_empty() && hdl_vhd.is_empty() {
        return Err(Stop::Refused("no Verilog, SystemVerilog or VHDL sources found".into()));
    }

    // ---- 3. constraints: refuse a build without pins unless asked for
    let native_ext = match flow.as_str() {
        "artix7" | "spartan7" | "kintex7" | "zynq7" => "xdc",
        "cyclonev" => "qsf",
        "gatemate" => "ccf",
        "gowin" => "cst",
        "ice40" => "pcf",
        "ecp5" | "machxo2" => "lpf",
        _ => "pdc",
    };
    let exact = xc7.is_some() || gw.is_some() || gm.is_some() || cv.is_some();
    let ReadConstraints { mut merged, native: mut native_txt, ignored } =
        read_constraints(&cons_files, native_ext, exact, req.auto_pins, &dev.family).map_err(Stop::Refused)?;
    if !ignored.is_empty() {
        let note = format!("Pins of {} not used: the file is for another device family", ignored.join(", "));
        ctx.log(&note);
        notes.push(note);
    }
    if merged.pins.is_empty() && !req.auto_pins && !req.allow_unconstrained {
        return Err(Stop::Refused(format!(
            "No pin constraints. Add a .{native_ext} file or enable Auto-assign pins (trial build){}",
            if req.custom_files.is_empty() { "" } else { "; or allow unconstrained pins" }
        )));
    }
    if ctx.cancelled() {
        return Err(Stop::Cancelled);
    }

    // ---- 4. synthesis
    ctx.stage("synth");
    let mut top_name_hint = cfg_top.clone();
    if !hdl_vhd.is_empty() {
        let Some(file) = convert_vhdl(tc, ctx, &hdl_vhd, &src_dir, &mut top_name_hint)? else {
            rep.notes = vec!["VHDL synthesis (GHDL) failed".into()];
            return Err(Stop::BuildFailed(Box::new(rep), "VHDL synthesis (GHDL) failed".into()));
        };
        hdl_v.push(file);
    }

    let out_ext = match flow.as_str() {
        "cyclonev" => "route.rbf",
        "gatemate" => "txt",
        "gowin" => "routed.json",
        "ice40" => "asc",
        "ecp5" | "machxo2" => "config",
        _ => "fasm",
    };
    let best_design_out = out_dir.join(format!("design.{}", out_ext));
    let bit_path = match flow.as_str() {
        "cyclonev" => out_dir.join("design.rbf"),
        "gowin" => out_dir.join("design.fs"),
        "ice40" => out_dir.join("design.bin"),
        _ => out_dir.join("design.bit"),
    };
    let gowin_packer = gw.as_ref()
        .map(|tools| gowin::Packer::prepare(tools, tc, &dev.die, &out_dir, &best_design_out, &bit_path))
        .transpose()?;

    let synth_json = out_dir.join("synth.json");
    let read_cmd = read_verilog_command(&out_dir, &hdl_v);
    let remap = xc7.is_some() && artix7::remap::enabled()?;
    let (top_opt, top_flag) = if top_name_hint.is_empty() {
        ("hierarchy -auto-top".to_string(), String::new())
    } else {
        (format!("hierarchy -top {}", top_name_hint), format!("-top {} ", top_name_hint))
    };
    let attached = match &req.scope {
        Some(s) => Some(scope_build::attach(tc, &synth_exe, ctx, req, s, &out_dir, scope_build::Source {
            read_cmd: &read_cmd, top_opt: &top_opt, flow: &flow, vhdl: !hdl_vhd.is_empty(), port_pins: &merged.pins,
        }, &mut rep)?),
        None => None,
    };
    let read_cmd = attached.as_ref().map_or(read_cmd, scope_build::Attached::read_cmd);
    let (top_opt, top_flag) = match &attached {
        Some(a) => (format!("hierarchy -top {}", a.top), format!("-top {} ", a.top)),
        None => (top_opt, top_flag),
    };
    if let Some(a) = &attached {
        top_name_hint = a.top.clone();
        a.constrain(&mut merged, &mut native_txt, native_ext);
        rep.scope = Some(a.build.clone());
    }
    // Yosys maps only the simplest description of a floating pin. Give every other one a value and an enable first.
    let tristate = tristate::prepare(
        tc, &synth_exe, ctx, &out_dir, &hdl_v, &read_cmd, &top_opt, &synthesis::mapper(&dev).unwrap_or_default(),
    )?;
    notes.extend(tristate.notes);
    let read_cmd = tristate.read.unwrap_or(read_cmd);
    // Keep Performance and the standard area candidate independent. Fast
    // build and alternate mappings can use the registered DSP adder.
    let pair_read = if remap && artix7::remap::product_pairs()?
        && xc7.as_ref().is_some_and(artix7::Tools::times_product_pairs) {
        format!("scratchpad -set fpgaflow.xc7.product_pairs 1; {read_cmd}")
    } else {
        read_cmd.clone()
    };
    let read_cmd = if xc7_fast { &pair_read } else { &read_cmd };
    let yfam = match (dev.yfam_name(), flow.as_str()) {
        ("", "nexus") => "lifcl".to_string(),
        ("", _) => "xo2".to_string(),
        (y, _) => y.to_string(),
    };
    // The synthesis scripts of the proven flow (scripts/synth.sh, scripts/build.sh): iCE40 with ABC9 and
    // the addsub1/shiftneg passes; ECP5, MachXO2/3/3D and Nexus with the upstream scripts as they are
    // (ABC9 with -dff there gives netlists nextpnr-machxo2 rejects and changes ECP5 behaviour).
    let ice_map = ice40_mapping(&hdl_v);
    let ice_dev = match dev.nextpnr_name() {
        n if n.starts_with("hx") => "-device hx ",
        n if n.starts_with("lp") || n.starts_with("lm") => "-device lp ",
        "up5k" => "-device u -dsp ",
        _ => "-device u ",
    };
    // A Gowin wide LUT consumes a tree of LUT4s and dedicated muxes.
    // Map directly to LUT4s when minimizing physical area.
    let gowin_opts = if gowin_area { "-nowidelut " } else { "" };
    let synthesis = match flow.as_str() {
        // ice40_dsp reconfigures *every* SB_MAC16 in the coarse pass.
        // Give existing instances a temporary, identical black-box type
        // so only inferred multiplies are mapped. Work on the elaborated
        // design to include generated instances and Verilog includes.
        "ice40" if dev.nextpnr_name() == "up5k" => {
            let synth = format!("synth_ice40 {ice_dev}{top_flag}");
            format!(
                "{read_cmd}; {top_opt}; {synth}-run :coarse; addsub1; shiftneg; \
                 select -assert-none t:__fpgaflow_mac16; copy SB_MAC16 __fpgaflow_mac16; \
                 chtype -set __fpgaflow_mac16 t:SB_MAC16; {synth}-run coarse:map_ram {ice_map}; \
                 chtype -set SB_MAC16 t:__fpgaflow_mac16; delete =__fpgaflow_mac16; \
                 {synth}-run map_ram: {ice_map}"
            )
        }
        "ice40" => format!(
            "{}; {}; synth_ice40 {}{}-run :coarse; addsub1; shiftneg; synth_ice40 {}{}-run coarse: {ice_map}",
            read_cmd, top_opt, ice_dev, top_flag, ice_dev, top_flag
        ),
        "artix7" | "spartan7" | "kintex7" | "zynq7" => artix7::synthesis(read_cmd, &top_opt, &top_flag, &hdl_v, artix7::library::Mode::Reference, xc7_fast),
        "gowin" if (gowin_area || product_router.is_some()) && dev.die == "GW5A-25A" => {
            // This version of synth_gowin only infers hard products on GW1N and GW2A.
            // Map supported products before alumacc lowers them into soft logic.
            use std::io::Write;
            fs::File::create_new(out_dir.join("fpgaflow_mult27.v"))
                .and_then(|mut f| f.write_all(include_bytes!("engine/gowin/mult27.v")))
                .map_err(|e| Stop::Refused(format!("Cannot stage the GW5A multiplier mapping: {e}")))?;
            let synth = format!("synth_gowin -family {yfam} {gowin_opts}{top_flag}");
            // Verilog can extend a concatenation to the product width. Lower
            // the processes and remove redundant operand bits before testing
            // DSP eligibility. Keep other operators on the standard path.
            format!("{read_cmd}; {top_opt}; {synth}-run :coarse; proc; wreduce t:$mul; techmap -map fpgaflow_mult27.v t:$mul; {synth}-run coarse:")
        }
        "cyclonev" => format!("{read_cmd}; {top_opt}; synth_intel_alm -family cyclonev -nodsp {top_flag}"),
        "gatemate" => format!("{read_cmd}; {top_opt}; synth_gatemate -luttree {top_flag}"),
        "gowin" => format!("{read_cmd}; {top_opt}; synth_gowin -family {yfam} {gowin_opts}{top_flag}"),
        "ecp5" => format!("{read_cmd}; {top_opt}; synth_ecp5 {top_flag}"),
        "machxo2" => format!(
            "{}; {}; synth_lattice -family {} {}; setattr -unset PULLMODE t:TRELLIS_IO a:PULLMODE=NONE %i",
            read_cmd, top_opt, yfam, top_flag
        ),
        _ => format!("{read_cmd}; {top_opt}; synth_lattice -family {yfam} {top_flag}"),
    };
    let synth_script = if gowin_area {
        let cleanup = if gowin_fast { "" } else { ";,&mfs" };
        format!("scratchpad -set abc9.script {}{cleanup}; {}; {WRITE_SYNTH_NETLIST}",
            gowin::logic::LUT4_SCRIPT, synthesis.trim_end())
    } else {
        format!("{}; {WRITE_SYNTH_NETLIST}", synthesis.trim_end())
    };
    let mut search = if xc7_fast {
        notes.push("7-series Fast build uses one mapping with a shorter ABC9 pass and adjusted placement and routing weights.".into());
        None
    } else if gowin_fast {
        notes.push("Gowin Fast build uses four-input LUTs and local arithmetic registers. It skips the final ABC9 optimization pass.".into());
        None
    } else if gowin_area {
        notes.push("Gowin Minimum area uses four-input LUTs, ABC9 area recovery and local arithmetic registers.".into());
        None
    } else {
        objective::Search::new(req.objective, &out_dir, xc7.is_some())?
    };
    let t_synth = Instant::now();
    let prior = key.as_ref()
        .filter(|_| search.is_none() && !req.force_rebuild && hdl_vhd.is_empty())
        .and_then(|keys| reuse::restore_synthesis(keys, &out_dir));
    rep.synthesis_reused = prior.is_some();
    if rep.synthesis_reused {
        let msg = "Restored synthesized netlist from a verified build.";
        ctx.log(msg);
        let _ = fs::write(out_dir.join("synth.log"), msg);
    } else {
        ctx.log("Synthesis (Yosys)…");
        let mut sc = objective::synthesis_command(tc, &synth_exe, &out_dir);
        #[cfg(not(windows))]
        if flow == "ice40" {
            // addsub1 / shiftneg passes as plugins where they are not linked into fpgaflow-synth
            let ext = if cfg!(target_os = "macos") { "dylib" } else { "so" };
            for pass in ["addsub1", "shiftneg"] {
                // Loading a plugin for a pass that is already compiled in makes Yosys stop with
                // "pass already exists", so ask fpgaflow-synth first.
                // (`help` exits 0 either way; an unknown name prints "No such command or cell type".)
                let built_in = tc
                    .cmd(&synth_exe)
                    .args(["-p", &format!("help {pass}")])
                    .output()
                    .map(|o| {
                        o.status.success()
                            && !String::from_utf8_lossy(&o.stdout).contains("No such command")
                            && !String::from_utf8_lossy(&o.stderr).contains("No such command")
                    })
                    .unwrap_or(false);
                if built_in {
                    continue;
                }
                let candidates = [
                    tc.root.join("lib").join("yosys").join(format!("{}-070.{}", pass, ext)),
                    tc.root.join("lib").join("yosys").join(format!("{}.{}", pass, ext)),
                    req.root.join("lib").join("yosys").join(format!("{}-070.{}", pass, ext)),
                ];
                if let Some(p) = candidates.iter().find(|p| p.is_file()) {
                    sc.arg("-m").arg(p);
                }
            }
        }
        use artix7::library::Mode as Xc7Library;
        let library = if xc7.is_some() {
            artix7::library::stage(tc, &synth_exe, &out_dir, search.is_some())?
        } else {
            Xc7Library::Reference
        };
        if library != Xc7Library::Reference {
            ctx.log(if library == Xc7Library::OnDemand {
                "Loading 7-series primitive and memory libraries on demand."
            } else {
                "Using verified precompiled 7-series declarations."
            });
            let pass = artix7::synthesis(read_cmd, &top_opt, &top_flag, &hdl_v, library, xc7_fast);
            sc.args(["-q", "-p", &format!("{pass}; {WRITE_SYNTH_NETLIST}")]);
        } else {
            sc.args(["-q", "-p", &synth_script]);
        }
        let mut so = if let Some(search) = &mut search {
            search.synthesize(tc, &synth_exe, &out_dir, ctx, sc, &pair_read, &top_opt, &top_flag, library)?
        } else {
            let given: Vec<_> = sc.get_args().map(std::ffi::OsStr::to_owned).collect();
            let first = ctx.run(sc, None)?;
            match ice40_retry(&synth_script, &first.output).filter(|_| flow == "ice40" && !first.success() && !ctx.cancelled()) {
                Some(script) => {
                    ctx.log("ABC9 cannot optimize across the registers of this design. Mapping again without that step.");
                    let mut retry = objective::synthesis_command(tc, &synth_exe, &out_dir);
                    // The last argument is the script. Plugins come before it.
                    retry.args(&given[..given.len() - 1]).arg(script);
                    ctx.run(retry, None)?
                }
                None => first,
            }
        };
        if library != Xc7Library::Reference && !so.success() && !ctx.cancelled() {
            ctx.log("Precompiled library synthesis failed. Retrying the original Verilog library.");
            let mut retry = objective::synthesis_command(tc, &synth_exe, &out_dir);
            retry.args(["-q", "-p", &synth_script]);
            so = ctx.run(retry, None)?;
        }
        if so.success() && (cv.is_some() || gm.is_some()) {
            if let Some((script,message)) = cyclonev::pad::remap(&synth_json,&synth_script,cv.is_some()) {
                ctx.log(message);
                notes.push(message.into());
                let mut retry = objective::synthesis_command(tc, &synth_exe, &out_dir);
                retry.args(["-q","-p",&script]);
                so = ctx.run(retry,None)?;
            }
        }
        let _ = fs::write(out_dir.join("synth.log"), &so.output);
        if !so.success() || !synth_json.is_file() {
            let errs = error_lines(&so.output, 12);
            if errs.is_empty() {
                for l in so.output.lines().filter(|l| !l.trim().is_empty()).rev().take(6).collect::<Vec<_>>().into_iter().rev() {
                    ctx.log(format!("  {}", l));
                }
            }
            for l in errs {
                ctx.log(format!("  {}", l));
            }
            if cfg!(windows) && so.output.contains("yosys-abc-") && std::env::temp_dir().to_string_lossy().contains(char::is_whitespace) {
                ctx.log("If ABC cannot open its files, set TMP and TEMP to a folder without spaces and restart Studio.");
            }
            ctx.log(format!("Synthesis failed. Log: {}", out_dir.join("synth.log").display()));
            rep.notes = vec!["Synthesis failed".into()];
            return Err(Stop::BuildFailed(Box::new(rep), "synthesis failed".into()));
        }
        ctx.log(format!("  done in {:.1} s", t_synth.elapsed().as_secs_f64()));
    }
    if ctx.cancelled() {
        return Err(Stop::Cancelled);
    }

    // The pin mapper, router, simulator and proof must all see the same synthesized design.
    let mut synthesized = read_netlist(&synth_json).ok();
    let SynthInterface { top: top_name, ports: port_bits, resources: routing_resources, mut check_ports } =
        synth_interface(synthesized.as_ref(), &top_name_hint, &flow, dev.nextpnr_name());
    if !valid_identifier(&top_name) {
        return Err(Stop::Refused(format!("top module '{}' cannot be handled (not a plain identifier)", top_name)));
    }
    if let Some(a) = &attached {
        a.hide_ports(&mut check_ports);
        if let Some(netlist) = &synthesized {
            a.check_memory(tc, &dev, &netlist["modules"][&top_name])?;
        }
    }
    let taken = attached.as_ref().and_then(|a| a.taken());
    if matches!(flow.as_str(), "machxo2" | "ecp5") {
        if let Some(netlist) = synthesized.as_mut() {
            define_startup(netlist, &top_name, &synth_json, ctx)?;
        }
    }
    let mut xc7_zero_init = 0;
    if xc7.is_some() {
        if let Some(netlist) = synthesized.as_mut() {
            xc7_zero_init = artix7::initialize(netlist, &top_name, &synth_json)?;
            if xc7_zero_init > 0 {
                ctx.log(format!("Synthesis: set {xc7_zero_init} unspecified 7-series flip-flop initial values to zero."));
            }
        }
    }
    let mut fast_products = false;
    let mut missing_product_delays = false;
    let mut product_input = None;
    let mut untimed_oreg = false;
    if let (Some(tools), Some(netlist)) = (gw.as_mut(), synthesized.as_ref()) {
        let module = &netlist["modules"][&top_name];
        if let Some((count, supported)) = gowin::dsp::profile(module, &dev.die) {
            let gw5 = dev.die == "GW5A-25A";
            let timing = if gw5 { product_router } else {
                gowin::Tools::product_router(tc, gowin_area, &dev.die, gowin_untimed)
            };
            if !supported {
                missing_product_delays = true;
                notes.push("Unmodeled Gowin multiplier configuration. Fmax unavailable.".into());
            } else if let Some((graph, router)) = timing {
                tools.set_product_graph(graph);
                pnr_exe = router;
                // Only consider a product route once its entire DSP profile and timing graph are known.
                fast_products = gowin_fast;
                let output_mode = if request_gw5_oreg || (gowin_area && !gw5 && !gowin_untimed) {
                    gowin::Tools::output_mode(&pnr_exe, gw5)
                } else {
                    None
                };
                if let Some(mode) = output_mode {
                    let mapped = out_dir.join("route_input.json");
                    if let Some((blocks, bits, kind)) = gowin::dsp::map_outputs(netlist, &top_name, &mapped, mode)
                        .map_err(Stop::Refused)? {
                        product_input = Some(mapped);
                        if gw5 {
                            untimed_oreg = true;
                            missing_product_delays = true;
                            notes.push(format!("Experimental GW5A mode moved {bits} synchronous flip-flops into {blocks} MULTALU27X18 output registers. Verification uses the original synth.json. Timing is unavailable for this build."));
                        } else {
                            notes.push(format!("Moved {bits} synchronous flip-flops into {blocks} {kind} output registers in route_input.json. Verification uses the original synth.json."));
                            notes.push("Estimated input setup includes an extra allowance for multiplication using the slower of the bypass and earlier-register paths. No silicon validation.".into());
                        }
                    } else if gw5 {
                        notes.push("No eligible GW5A multiplier output registers. Keeping the timed build.".into());
                    }
                }
                if !untimed_oreg {
                    let description = if product_input.is_some() { "combinational and registered" } else { "combinational" };
                    let kind = if gw5 { "MULTALU27X18" } else { "Gowin multiplier" };
                    notes.push(format!("{count} {kind} blocks. Timing models include experimental Apicula {description} multiplier delays."));
                }
            } else {
                missing_product_delays = true;
                notes.push(format!("{} multiplier delays are absent from the stock graph. Fmax unavailable. Run scripts/build_gowin_databases.py --die {} and install the matching LogicRook router.", dev.die, dev.die));
            }
        }
    }
    let logic_router = gowin_area && !gowin_untimed && !untimed_oreg && synthesized.as_ref()
        .and_then(|design| design["modules"][&top_name]["cells"].as_object())
        .is_some_and(|cells| gowin::logic::eligible(cells, fast_products));
    let mut lut_input = None;
    if let Some(netlist) = synthesized.as_ref().filter(|_| logic_router && gowin_fast && !fast_products) {
        let mapped = out_dir.join("route_input.json");
        if let Some(saved) = gowin::map_luts(netlist, &top_name, &dev.die, &mapped)
            .map_err(Stop::Refused)? {
            lut_input = Some(mapped);
            notes.push(format!("Shared XOR terms and reassigned LUT inputs in route_input.json. Removed {saved} logic LUTs before placement. Verification uses the original synth.json."));
        }
    }
    if logic_router {
        let network = if fast_products { "Gowin multiplier network with alternate routing weights" } else { "Gowin LUT network" };
        notes.push(format!("{network}. Router2 runs first. A failed route or timing check retries with Router1."));
    }
    let mut cfg_clk = cfg.get("CLK").cloned().unwrap_or_default();
    if !cfg_clk.is_empty() && !port_bits.iter().any(|(n, _)| *n == cfg_clk) {
        ctx.log(format!("Note: design.cfg names clock {}, which is not a port of {}", cfg_clk, top_name));
        cfg_clk.clear();
    }
    if cfg_clk.is_empty() {
        // a clock constraint on a port, else the one clock-like port name
        cfg_clk = merged
            .clocks
            .keys()
            .find(|k| port_bits.iter().any(|(n, w)| n == *k && *w == 1))
            .cloned()
            .unwrap_or_default();
    }
    if cfg_clk.is_empty() {
        let guesses: Vec<&String> = port_bits.iter().filter(|(n, w)| *w == 1 && is_clock_name(n)).map(|(n, _)| n).collect();
        if guesses.len() == 1 {
            cfg_clk = guesses[0].clone();
        }
    }

    // Include each bidirectional pad in the four-state comparison.
    if (gm.is_some() || cv.is_some()) && !check_ports.inouts.is_empty() {
        cyclonev::pad::observe(&mut check_ports,&port_bits).map_err(Stop::Refused)?;
    }
    // What the simulation compares. The router and the mapping search keep the plain port list.
    let mut compared = check_ports.clone();
    if gm.is_none() && cv.is_none() {
        cyclonev::pad::observe(&mut compared, &port_bits).map_err(Stop::Refused)?;
    }
    compared.floating = tristate.floating.clone();
    // ---- 5. pins
    let native_cons = out_dir.join(format!("pins.{}", native_ext));
    let use_verbatim = !req.auto_pins && !native_txt.trim().is_empty();
    if let Some(tools) = &xc7 {
        let trial = req.auto_pins || req.allow_unconstrained;
        artix7::prepare(tools, &mut merged, &port_bits, &check_ports, &cfg_clk, req.freq, trial).map_err(Stop::Refused)?;
        fs::write(&native_cons, artix7::write(&merged)).map_err(|e|Stop::Refused(e.to_string()))?;
        if trial { notes.push("Trial XDC pin assignments. Do not load this image on a board.".into()); }
        notes.push(tools.router_detail.to_string());
        notes.push("OpenXC7 experimental timing estimate. Validate the selected speed grade and board independently.".into());
    } else if cv.is_some() {
        let mapping = "Mistral has no DSP placement or encoding. Mapping multipliers to logic (-nodsp).";
        ctx.log(mapping);
        notes.push(mapping.into());
        cyclonev::validate_project(&dev.device,&merged,&check_ports, cfg.get("BOARD").is_some_and(|v| v == "custom")).map_err(Stop::Refused)?;
        fs::write(&native_cons,cyclonev::write(&merged)).map_err(|e|Stop::Refused(e.to_string()))?;
        notes.push("Experimental Cyclone V FPGA logic only. Timing does not model speed grades. No hardware or HPS validation.".into());
    } else if gm.is_some() {
        gatemate::validate(&dev.device,&merged,&check_ports, cfg.get("BOARD").is_some_and(|v| v == "custom"), &cfg_clk).map_err(Stop::Refused)?;
        if merged.pins.values().any(|pin|pin.starts_with("IO_WA_")) {
            notes.push("GateMate WA pins also serve configuration. Check external drivers and boot wiring before using these pins.".into());
        }
        fs::write(&native_cons,&native_txt).map_err(|e|Stop::Refused(e.to_string()))?;
        notes.push("GateMate preview. No hardware validation. Routed checks cover supported logic and I/O modes.".into());
    } else if gw.is_some() {
        let trial = req.auto_pins || req.allow_unconstrained;
        gowin::prepare(&dev.device, &pkg, &mut merged, &port_bits, &cfg_clk, trial).map_err(Stop::Refused)?;
        gowin::validate_io(&dev.device, &merged, &check_ports).map_err(Stop::Refused)?;
        fs::write(&native_cons, gowin::write(&merged)).map_err(|e|Stop::Refused(e.to_string()))?;
        if trial { notes.push("Trial CST pin assignments. Do not load this image on a board.".into()); }
        if let Some(graph) = gowin::legacy_graph(&dev.device, &choice.part) {
            notes.push(format!("Archived Apicula 0.18 order code {}. Router target {graph} on {}. Use pins.cst for the actual package.", choice.part, dev.die));
        }
        notes.push(format!("Apicula {}. No board validation.", dev.die));
    } else if use_verbatim {
        fs::write(&native_cons, &native_txt).map_err(|e| Stop::Refused(format!("cannot write {}: {}", native_cons.display(), e)))?;
    } else {
        if req.auto_pins {
            let avail = load_package_pins(tc, &dev, &pkg, true);
            if avail.is_empty() {
                return Err(Stop::Refused(format!("auto-pins: no pin database for {} {}", dev.device, pkg)));
            }
            // The file can still be the one of another package.
            let known = load_package_pins(tc, &dev, &pkg, false);
            let missing = drop_missing_pins(&mut merged.pins, &known);
            if !missing.is_empty() {
                let note = format!("Pins that {pkg} does not have were replaced: {}", missing.join(", "));
                ctx.log(&note);
                notes.push(note);
            }
            let mut bits: Vec<String> = Vec::new();
            for (pname, width) in &port_bits {
                if *width == 1 {
                    bits.push(pname.clone());
                } else {
                    for b in 0..*width {
                        bits.push(format!("{}[{}]", pname, b));
                    }
                }
            }
            let mut used: HashSet<String> = merged.pins.values().cloned().collect();
            let need: Vec<&String> = bits.iter().filter(|b| !merged.pins.contains_key(*b)).collect();
            let free = avail.iter().filter(|p| !used.contains(*p)).count();
            if need.len() > free {
                return Err(Stop::Refused(format!(
                    "auto-pins: the design has {} unconstrained port bits but package {} has only {} free pins",
                    need.len(),
                    pkg,
                    free
                )));
            }
            let preferred_clk = if flow == "ice40" && !cfg_clk.is_empty() && !merged.pins.contains_key(&cfg_clk) {
                ice40_gbuf_pins(tc, &dev, &pkg).into_iter().find(|p| !used.contains(p))
            } else {
                None
            };
            let mut assigned = 0usize;
            if let Some(p) = preferred_clk {
                merged.pins.insert(cfg_clk.clone(), p.clone());
                used.insert(p);
                assigned += 1;
            }
            let mut pool = avail.iter().filter(|p| !used.contains(*p));
            for b in &bits {
                if merged.pins.contains_key(b) {
                    continue;
                }
                if let Some(p) = pool.next() {
                    merged.pins.insert(b.clone(), p.clone());
                    assigned += 1;
                }
            }
            ctx.log(format!(
                "Pins: {} auto-assigned in {} (trial build: the pins know nothing of any board)",
                assigned, pkg
            ));
            notes.push("Pins were auto-assigned (trial build): do not load this bitstream onto a board".into());
        }
        if !cfg_clk.is_empty() && !merged.clocks.contains_key(&cfg_clk) && req.freq > 0.0 && native_ext != "pcf" {
            merged.clocks.insert(cfg_clk.clone(), req.freq);
        }
        fs::write(&native_cons, write_constraints_text(&merged, native_ext))
            .map_err(|e| Stop::Refused(format!("cannot write {}: {}", native_cons.display(), e)))?;
    }
    if req.allow_unconstrained && !req.auto_pins && xc7.is_none() {
        notes.push("Unconstrained ports were allowed: nextpnr chose their pins".into());
    }

    let native_cons = if flow == "machxo2" {
        lattice_parts::router_lpf(&choice, &native_cons, &port_bits).map_err(Stop::Refused)?
    } else if gw.is_some() {
        gowin::router_constraints(&dev.device, &pkg, &merged, &native_cons).map_err(Stop::Refused)?
    } else { native_cons };

    // ---- 6. place & route, seeds in parallel
    ctx.stage("pnr");
    let notes_before_routing = notes.len();
    // A source edit can disappear in synthesis but still change the RTL
    // that Icarus sees. Only the circuit and its proof can be carried over.
    let implementation = key.as_ref()
        .filter(|_| search.is_none() && !req.force_rebuild && !rep.synthesis_reused && hdl_vhd.is_empty())
        .and_then(|keys| {
            let (iv, vvp) = (tc.iverilog.as_ref()?, tc.vvp.as_ref()?);
            let hit = reuse::restore_implementation(keys, &out_dir, &native_cons, routing_resources)?;
            Some((hit, iv, vvp))
        });
    if let Some((mut hit, iv, vvp)) = implementation {
        if ctx.cancelled() { return Err(Stop::Cancelled); }
        ctx.log("Synthesized netlist and constraints match a verified build. Reusing its routes, bitstream and formal proof.");
        let _ = ctx.tx.send(BuildEvent::Progress(BuildProgress::Seeds {
            finished: hit.seeds.len(), total: hit.seeds.len(),
        }));
        ctx.stage("pack");
        ctx.log(format!("Restored bitstream (sha256 {}…)", &hit.sha256[..8]));
        ctx.stage("timing");
        ctx.log(format!("Restored timing: {:.2} MHz (target {:.2} MHz) — met", hit.fmax, hit.target_mhz));
        let _ = ctx.tx.send(BuildEvent::Progress(BuildProgress::Timing {
            state: hit.timing_state.clone(), mhz: hit.fmax, target: hit.target_mhz,
        }));
        ctx.stage("check");
        let started = Instant::now();
        let post = fs::read_to_string(out_dir.join("post_route.json"))
            .map_err(|e| Stop::Refused(format!("Could not read the verified post-route model: {e}")))?;
        let program = compile_post_pnr_check(
            tc, ctx, iv, &out_dir, &src_dir, &hdl_v, &top_name, &cfg_clk,
            &compared, &post, reset_cycles, None, taken,
        )?;
        let result = run_compiled_check(tc, ctx, vvp, &out_dir, program, reset_cycles)?;
        hit.check_state = result.state.into();
        hit.check_line = result.line;
        let route_notes = std::mem::take(&mut hit.notes);
        notes.extend(route_notes.iter().cloned().chain(result.note));
        hit.notes = notes;
        ctx.log(format!("  {} ({:.1} s)", hit.check_line, started.elapsed().as_secs_f64()));
        let _ = ctx.tx.send(BuildEvent::Progress(BuildProgress::Simulation {
            state: hit.check_state.clone(), line: hit.check_line.clone(),
        }));
        if ctx.cancelled() { return Err(Stop::Cancelled); }
        ctx.stage("formal");
        ctx.log(format!("Restored proof. {}", hit.formal_line));
        if let (Some(mut keys), Some(winner)) = (key, hit.selected_seed) {
            keys.route_notes = route_notes;
            let _ = reuse::remember(keys, &hit, winner, routing_resources);
        }
        return Ok(finish_report(ctx, hit, t_start));
    }
    let n_seeds = routing::seed_count(&flow, &req.effort, req.seeds);

    // Rank routes with the same independent timer that determines the final verdict.
    // Run it in the seed worker so the concurrency limit also covers timing.
    let timer = tc.time_ice40.as_deref().filter(|_| flow == "ice40" && dev.timer != "no");
    let seed_results: Mutex<Vec<SeedOut>> = Mutex::new(Vec::new());
    let extension = prior.zip(key.as_ref()).and_then(|(entry, keys)| {
        entry.compatible_trials(keys, &native_cons, routing_resources, timer.is_some())
            .map(|entry| (entry, keys))
    });
    let retained = extension.as_ref().map(|(entry, _)| entry.retained_ids()).unwrap_or_default();
    let allow_unc = req.allow_unconstrained && !req.auto_pins;
    let cancel: &AtomicBool = ctx.cancel;
    let checks_wanted = !req.no_check;
    let want_proof = checks_wanted && !req.no_formal && dev.formal != "no";
    let machxo = flow == "machxo2";
    let txw = ctx.tx.clone();
    let compare_models = gowin_untimed && !missing_product_delays && gowin::comparison::available(&pnr_exe);
    let route = |seed: u32, reused: usize, total: usize, label: &str, folder: &Path, synth_json: &Path,
                 routing_resources: routing::Resources, shared_enables: bool, seed_results: &Mutex<Vec<SeedOut>>| {
        let (out_dir, pnr_exe, flow, dev, pkg, native_cons, choice) =
            (&out_dir, &pnr_exe, &flow, &dev, &pkg, &native_cons, &choice);
        let t0 = Instant::now();
        let config = folder.join(format!("s{}.{}", seed, out_ext));
        let seed_json = folder.join(format!("s{}_post.json", seed));
        // Gowin packs the routed JSON directly.
        let seed_out = if gw.is_some() { seed_json.clone() } else { config };
        let seed_log = folder.join(format!("s{}.log", seed));
        let run = |logic: bool, compare: bool| {
            let mut c = tc.standalone_cmd(pnr_exe);
            // The bundled writer keeps field and wire order in its compact layout.
            // Older nextpnr binaries ignore this variable.
            c.env("FPGAFLOW_COMPACT_JSON", "1");
            c.current_dir(out_dir).arg("--json").arg(synth_json);
            match flow.as_str() {
                "artix7" | "spartan7" | "kintex7" | "zynq7" => {
                    c.current_dir(folder);
                    let tools = xc7.as_ref().unwrap();
                    tools.route(&mut c, folder, seed);
                    if xc7_fast {
                        tools.fast_route(&mut c, shared_enables);
                    }
                }
                "cyclonev" => {
                    c.arg("--device").arg(&choice.part)
                        .arg("--qsf").arg(native_cons)
                        .arg("--rbf").arg(&seed_out)
                        .arg("--report").arg(folder.join(format!("s{seed}.report.json")));
                }
                "gatemate" => {
                    gm.as_ref().unwrap().configure(&mut c);
                    c.args(["--device",&choice.part])
                        .arg("--vopt").arg(format!("ccf={}",native_cons.display()))
                        .arg("--vopt").arg(format!("out={}",seed_out.display()))
                        .arg("--report").arg(folder.join(format!("s{seed}.report.json")));
                }
                "gowin" => {
                    gw.as_ref().unwrap().configure_router(&mut c, pnr_exe);
                    let graph = gowin::legacy_graph(&dev.device, &choice.part).unwrap_or(&choice.part);
                    c.arg("--device").arg(graph).arg("--vopt").arg(format!("family={}", dev.die))
                        .arg("--vopt").arg(format!("cst={}", native_cons.display()))
                        .arg("--report").arg(folder.join(format!("s{seed}.report.json")));
                }
                "ice40" => {
                    c.arg(format!("--{}", dev.nextpnr_name()))
                        .args(["--package", pkg.as_str()])
                        .arg("--pcf")
                        .arg(native_cons)
                        .arg("--asc")
                        .arg(&seed_out)
                        .args(["--opt-timing", "--placer", "heap", "--router", "router1"]);
                    if allow_unc {
                        c.arg("--pcf-allow-unconstrained");
                    }
                }
                "ecp5" => {
                    objective::ecp5_options(&mut c, dev, pkg, &choice.speed, native_cons, allow_unc);
                    c.arg("--textcfg").arg(&seed_out);
                }
                "machxo2" => {
                    c.args(["--device", lattice_parts::router_code(&choice.part)])
                        .arg("--lpf")
                        .arg(native_cons)
                        .arg("--textcfg")
                        .arg(&seed_out)
                        .args([
                            "--placer", "heap", "--router", "router1", "--ff-ofx",
                        ]);
                    if allow_unc {
                        c.arg("--lpf-allow-unconstrained");
                    }
                }
                _ => {
                    c.args(["--device", lattice_parts::router_code(&choice.part)])
                        .arg("--pdc")
                        .arg(native_cons)
                        .arg("--fasm")
                        .arg(&seed_out)
                        .args([
                            "--placer", "heap", "--router", "router1",
                        ]);
                    if allow_unc {
                        c.arg("--pdc-allow-unconstrained");
                    }
                }
            }
            if let Some(profile) = routing::Profile::select(flow, seed, n_seeds, routing_resources, &req.effort) {
                profile.apply(&mut c);
            }
            if untimed_oreg {
                c.args(["--vopt", "untimed-oreg", "--no-tmdriv"]);
            } else if gowin_untimed {
                c.args(["--vopt", "untimed", "--no-tmdriv"]);
                if compare {
                    c.arg("--gowin-compare-models");
                }
            } else {
                let freq_arg = if req.freq > 0.0 { req.freq } else { 100.0 };
                c.args(["--freq", &format!("{}", freq_arg)]);
            }
            c.args(["--seed", &seed.to_string()])
                .arg("--timing-allow-fail")
                .arg("--write")
                .arg(&seed_json);
            if logic {
                c.args(["--router", "router2"]);
                if fast_products {
                    c.arg("--router2-alt-weights");
                }
            }
            run_quiet(c, Some(cancel), None)
        };
        let o = if logic_router {
            gowin::logic::route(|logic| run(logic, false), req.freq, folder, seed, &seed_json, cancel)
        } else {
            let trial = run(false, compare_models);
            // A diagnostic failure must not prevent an otherwise valid build.
            if compare_models && !trial.success() && !cancel.load(Ordering::Relaxed) {
                run(false, false)
            } else {
                trial
            }
        };
        let _ = fs::write(&seed_log, &o.output);
        if o.end == ProcEnd::Cancelled {
            return;
        }
        let ok = o.success() && seed_out.is_file();
        if ok {
            if let Some(tools) = &xc7 {
                tools.save_delay(folder, seed);
            }
        }
        let mhz = if ok && !gowin_untimed && !missing_product_delays {
            parse_pnr_fmax(&o.output)
        } else {
            None
        };
        let measured = if ok && !cancel.load(Ordering::Relaxed) {
            timer.and_then(|exe| time_ice40(tc, exe, dev, &seed_out, cancel))
        } else {
            None
        };
        // The chart and report show the time until the seed's clock estimate is ready.
        let secs = t0.elapsed().as_secs_f64();
        let line = if let Some((f, _)) = &measured {
            format!("  seed {:>2}  {:>7.2} MHz (icetime)  {:.1} s", seed, f, secs)
        } else {
            match (&o.end, ok, mhz) {
                (_, true, Some(m)) => format!("  seed {:>2}  {:>7.2} MHz  {:.1} s", seed, m, secs),
                (_, true, None) if gowin_untimed || untimed_oreg =>
                    format!("  seed {:>2}  routed without timing  {:.1} s", seed, secs),
                (_, true, None) if missing_product_delays =>
                    format!("  seed {:>2}  multiplier delays unavailable  {:.1} s", seed, secs),
                (_, true, None) => format!("  seed {:>2}  no clocked path  {:.1} s", seed, secs),
                (ProcEnd::Exited(rc), false, _) => format!("  seed {:>2}  failed (exit {})  {:.1} s", seed, rc, secs),
                (ProcEnd::SpawnFailed(e), false, _) => format!("  seed {:>2}  could not start nextpnr: {}", seed, e),
                _ => format!("  seed {:>2}  failed  {:.1} s", seed, secs),
            }
        };
        let line = if label.is_empty() { line } else { format!("{label}{line}") };
        let _ = txw.send(BuildEvent::Log(line));
        let mut results = seed_results.lock().unwrap_or_else(|e| e.into_inner());
        results.push(SeedOut {
            seed,
            end: o.end,
            secs,
            mhz,
            timer: measured,
            out: seed_out,
            json: seed_json,
            log: seed_log,
        });
        // Publish under the same lock to preserve completion order.
        let _ = txw.send(BuildEvent::Progress(BuildProgress::Seeds {
            finished: results.len() + reused,
            total,
        }));
    };
    let prepare_proof = |netlist: Option<Value>| {
        if xc7.is_some() {
            let gold = want_proof && !ctx.cancelled() &&
                netlist.is_some_and(|n| artix7::reference(n, &top_name, &out_dir).is_ok());
            return (true, gold);
        }
        let models_ready = fs::write(out_dir.join("io_stubs.v"), IO_STUBS_V).is_ok();
        let gold_ready = want_proof && models_ready && !ctx.cancelled() && netlist.is_some_and(|netlist| {
            if gw.is_some() {
                return gowin::reference(netlist, &top_name, &out_dir).is_ok();
            }
            tie_unrouted_inputs(netlist, &out_dir.join("synth_formal.json"), machxo, false).is_ok()
        });
        (models_ready, gold_ready)
    };
    let placement_input = |folder: &Path, synth_json: &Path, netlist: Option<&Value>| {
        // Map once per trial. The proof uses the unmodified synthesis result.
        let mapped = folder.join("route_input.json");
        if remap && synth_json != mapped {
            match artix7::remap::prepare(netlist, synth_json, &top_name, &mapped, xc7_fast) {
                Ok(Some(mapping)) => {
                    let message = mapping.message;
                    ctx.log(if flow == "artix7" {message} else {message.replacen("Artix-7", &dev.family, 1)});
                    (mapped, mapping.shared_enables)
                }
                Ok(None) => (synth_json.to_owned(), false),
                Err(e) => {
                    ctx.log(format!("7-series mapping skipped ({e}). Routing the synthesis result."));
                    (synth_json.to_owned(), false)
                }
            }
        } else { (synth_json.to_owned(), false) }
    };
    let run_seeds = |retry: bool, netlist: Option<Value>, folder: &Path, synth_json: &Path,
                     resources: routing::Resources, seed_results: &Mutex<Vec<SeedOut>>| {
        let reused = if retry { 0 } else { retained.len() };
        let pending = if retry { retained.len() } else { n_seeds as usize - reused };
        let (mapped, shared_enables) = if let Some(input) = product_input.as_ref().or(lut_input.as_ref()) {
            (input.clone(), false)
        } else if retry { (synth_json.to_owned(), false) } else { placement_input(folder, synth_json, netlist.as_ref()) };
        let synth_json = mapped.as_path();
        let jobs = routing::jobs(&flow, pending, synth_json);
        let next = Mutex::new((1..=n_seeds).filter(|seed| retained.binary_search(seed).is_ok() == retry));
        let finished = n_seeds as usize - pending;
        let _ = txw.send(BuildEvent::Progress(BuildProgress::Seeds { finished, total: n_seeds as usize }));
        if reused > 0 {
            ctx.log(format!("Reusing {reused} verified seed results. Routing {pending} more."));
        } else if retry {
            ctx.log(format!("Could not reuse all route results. Running the remaining {pending} seeds."));
        } else {
            ctx.log(format!("Place & route (nextpnr): {pending} seeds, {jobs} at a time"));
        }
        let drain = || {
            while !cancel.load(Ordering::Relaxed) {
                let seed = next.lock().unwrap_or_else(|e| e.into_inner()).next();
                let Some(seed) = seed else { break };
                route(seed, reused, n_seeds as usize, "", folder, synth_json, resources, shared_enables, seed_results);
            }
        };
        std::thread::scope(|s| {
            for running in 0..jobs {
                // The shared queue still runs every pending seed if the OS
                // cannot start another worker. Fall back to this thread if needed.
                if std::thread::Builder::new().spawn_scoped(s, &drain).is_err() {
                    if running == 0 {
                        drain();
                    }
                    break;
                }
            }
            // Prepare the proof input once, while the first group routes.
            if retry || folder != out_dir { return (false, false); }
            prepare_proof(netlist)
        })
    };
    let (models_ready, gold_ready, routing_resources) = if let Some(mut search) = search {
        // Compare each candidate with the same constraints. Only the winner
        // becomes the canonical synthesis input to simulation, proof and reuse.
        drop(synthesized);
        search.screen(ctx, tc, &pnr_exe, &dev, &pkg, &choice.speed, &native_cons,
            allow_unc, &top_name, &check_ports, routing_resources)?;
        let pair_top = remap.then_some(top_name.as_str());
        let (routes, resources, report) = search.choose(
            ctx, req.objective, req.freq, &out_dir, pair_top,
            |search, first| search.batch(ctx, n_seeds, first,
                |folder, input| placement_input(folder, input, None).0,
                |seed, total, label, folder, input, resources, results|
                    route(seed, 0, total, label, folder, input, resources, false, results)),
            |folder, json, resources| {
                let bucket = Mutex::new(Vec::new());
                run_seeds(false, None, folder, json, resources, &bucket);
                bucket.into_inner().unwrap_or_else(|e| e.into_inner())
            },
        )?;
        rep.optimization = Some(report);
        *seed_results.lock().unwrap_or_else(|e| e.into_inner()) = routes;
        let gold = if want_proof { read_netlist(&synth_json).ok() } else { None };
        let (models, ready) = prepare_proof(gold);
        (models, ready, resources)
    } else {
        let (models, ready) = run_seeds(false, synthesized, &out_dir, &synth_json, routing_resources, &seed_results);
        (models, ready, routing_resources)
    };
    if remap && out_dir.join("route_input.json").is_file() {
        notes.push("7-series placement used route_input.json. The synthesis reference is synth.json.".into());
    }
    let row = |r: &SeedOut, mhz| SeedRow {
        seed: r.seed,
        routing: if gowin_untimed || untimed_oreg {
            "Gowin untimed placement".into()
        } else if logic_router {
            if out_dir.join(format!("s{}.router2.log", r.seed)).is_file() {
                "Gowin Router1 after Router2 retry".into()
            } else if fast_products {
                "Gowin Router2 with alternate weights".into()
            } else {
                "Gowin Router2".into()
            }
        } else {
            routing::Profile::select(&flow, r.seed, n_seeds, routing_resources, &req.effort)
                .map(|p| p.description()).unwrap_or_else(|| "Timing-driven placement".to_string())
        },
        rc: match &r.end {
            ProcEnd::Exited(0) if !r.out.is_file() => "missing".into(),
            ProcEnd::Exited(c) => c.to_string(),
            ProcEnd::SpawnFailed(_) => "spawn".into(),
            ProcEnd::TimedOut => "timeout".into(),
            ProcEnd::Cancelled => "cancelled".into(),
        },
        seconds: r.secs,
        mhz,
    };
    if ctx.cancelled() { return Err(Stop::Cancelled); }
    if let Some((entry, keys)) = extension {
        let new = seed_results.lock().unwrap_or_else(|e| e.into_inner()).iter()
            .filter(|r| r.json.is_file())
            .map(|r| row(r, if timer.is_some() { r.timer.as_ref().map(|t| t.0) } else { r.mhz }))
            .collect();
        let decision = entry.merge(keys, new, &out_dir, t_start);
        if ctx.cancelled() { return Err(Stop::Cancelled); }
        match decision {
            reuse::Expansion::OriginalWinner(hit) => {
                ctx.log(format!("Seed {} still wins. Restored its verified files and checks.", hit.selected_seed.unwrap_or_default()));
                ctx.log(format!("Result: VERIFIED ({:.2} MHz)", hit.fmax));
                return Ok(*hit);
            }
            reuse::Expansion::NewWinner(rows) => {
                ctx.log("A new route won. Packing and verifying the new result.");
                rep.reused_seeds = retained.clone();
                rep.seeds = rows;
            }
            reuse::Expansion::Retry => {
                run_seeds(true, None, &out_dir, &synth_json, routing_resources, &seed_results);
                if ctx.cancelled() { return Err(Stop::Cancelled); }
            }
        }
    }
    let mut results = seed_results.into_inner().unwrap_or_else(|e| e.into_inner());
    results.sort_by_key(|r| r.seed);
    // Never rank mixed clock estimates. If a timer failed, preserve the nextpnr
    // ranking and still use the independent measurement for the selected route.
    if timer.is_some() && results.iter().filter(|r| r.end == ProcEnd::Exited(0) && r.out.is_file()).all(|r| r.timer.is_some()) {
        for r in &mut results {
            r.mhz = r.timer.as_ref().map(|t| t.0);
        }
    } else if timer.is_some() {
        ctx.log("Incomplete icetime results. Ranking all seeds with nextpnr.");
    }
    if rep.reused_seeds.is_empty() {
        rep.seeds = results.iter().map(|r| row(r, r.mhz)).collect();
    }
    let ok_seeds: Vec<&SeedOut> = results.iter().filter(|r| r.end == ProcEnd::Exited(0) && r.out.is_file()).collect();
    // With retained scores we reach here only if one of the new routes won.
    let best = ok_seeds.iter().copied()
        .max_by(|a, b| reuse::rank((a.seed, a.mhz), (b.seed, b.mhz)));
    let Some(best) = best else {
        ctx.log("Place & route failed on every seed.");
        let mut shown = HashSet::new();
        for r in results.iter().take(4) {
            if let Ok(t) = fs::read_to_string(&r.log) {
                for l in error_lines(&t, 6) {
                    if shown.insert(l.clone()) {
                        ctx.log(format!("  {}", l));
                    }
                }
            }
        }
        if let Some(r) = results.first() {
            ctx.log(format!("Log: {}", r.log.display()));
        }
        rep.notes = vec!["Place & route failed on every seed".into()];
        return Err(Stop::BuildFailed(Box::new(rep), "place & route failed".into()));
    };
    if let Err(e) = routing::save_route(&best.out, &best_design_out)
        .and_then(|_| fs::copy(&best.log, out_dir.join("best.log")))
    {
        let why = format!("Could not save the selected route: {e}");
        rep.notes = vec![why.clone()];
        return Err(Stop::BuildFailed(Box::new(rep), why));
    }
    rep.selected_seed = Some(best.seed);
    let best_mhz = best.mhz;
    ctx.log(format!(
        "Best seed: {}{}",
        best.seed,
        best.mhz.map(|m| format!(" ({:.2} MHz)", m)).unwrap_or_default()
    ));
    let best_log_txt = fs::read_to_string(out_dir.join("best.log")).unwrap_or_default();
    let hold_violation = gw.is_some() && best_log_txt.contains("Warning: Hold/min time violation");
    if hold_violation {
        notes.push("Gowin hold time violation. The setup frequency estimate cannot establish timing closure. Inspect best.log for the affected paths.".into());
    }
    rep.utilization = crate::core::parse_utilization_text(&best_log_txt);
    if xc7.is_some() {
        artix7::save_metrics(&mut rep, best.seed).map_err(|e| Stop::BuildFailed(Box::new(rep.clone()), e))?;
        let dsp_count = rep.utilization.iter()
            .filter(|item| matches!(item.name.as_str(), "DSP48E1_DSP48E1" | "DSP48E1"))
            .map(|item| item.used)
            .sum();
        if let Some(note) = artix7::product_timing_note(&best_log_txt, dsp_count) {
            notes.push(note);
        }
    }

    // ---- 7. bitstream
    ctx.stage("pack");
    let mut pc = tc.standalone_cmd(&pack_exe);
    pc.current_dir(&out_dir);
    match flow.as_str() {
        "artix7" | "spartan7" | "kintex7" | "zynq7" => {}, // pack_checked builds the part-specific commands.
        "cyclonev" | "gatemate" => {
            if let Some(ref tools)=gm {tools.configure(&mut pc);}
            if cv.is_some(){
                let routed=fs::read(&best.json).map_err(|err| Stop::BuildFailed(Box::new(rep.clone()),err.to_string()))?;
                cyclonev::check_routed(&dev.device,&routed,&merged).map_err(|e|Stop::BuildFailed(Box::new(rep.clone()),e))?;
                notes.push("Routed Cyclone V pad assignments match every QSF location.".into());
            }
            let metrics=out_dir.join(format!("s{}.report.json",best.seed));
            let bytes=fs::read(metrics).map_err(|e|Stop::BuildFailed(Box::new(rep.clone()),format!("Missing route metrics: {e}")))?;
            rep.utilization=gatemate::usage(&bytes).map_err(|e|Stop::BuildFailed(Box::new(rep.clone()),e))?;
            fs::write(out_dir.join("route.report.json"),bytes).map_err(|e|Stop::Refused(e.to_string()))?;
            pc.arg(&best_design_out).arg(&bit_path);
        }
        "gowin" => {
            let packer = gowin_packer.as_ref().expect("Gowin tools");
            gowin::check_pads(&dev, &choice, &merged, &best.json)
                .map_err(|why| Stop::BuildFailed(Box::new(rep.clone()), why))?;
            if dev.die == "GW1N-2" {
                notes.push("Experimental GW1N-1P5C digital logic. This graph lacks dedicated clock routes and PLL support. Treat timing as provisional. No hardware validation.".into());
            }
            if packer.accelerated {
                notes.push("Apicula with native MessagePack, NumPy and CRC extensions.".into());
            }
            let metrics = best.json.with_file_name(format!("s{}.report.json",best.seed));
            let bytes = fs::read(&metrics)
                .map_err(|e| Stop::BuildFailed(Box::new(rep.clone()), format!("Missing Gowin route metrics: {e}")))?;
            let bytes = gowin::package_metrics(&dev.device, &pkg, bytes)
                .map_err(|why| Stop::BuildFailed(Box::new(rep.clone()), why))?;
            rep.utilization = crate::core::gowin_utilization(&bytes)
                .map_err(|e| Stop::BuildFailed(Box::new(rep.clone()), format!("Invalid Gowin route metrics: {e}")))?;
            fs::write(out_dir.join("route.report.json"), bytes)
                .map_err(|e| Stop::BuildFailed(Box::new(rep.clone()), format!("Saving Gowin route metrics failed: {e}")))?;
        }
        "ice40" => {
            lattice_parts::ice40_capacity(&dev.device, &mut rep.utilization)
                .map_err(|why| Stop::BuildFailed(Box::new(rep.clone()), why))?;
            pc.arg(&best_design_out).arg(&bit_path);
        }
        "ecp5" => {
            pc.arg("--db").arg(tc.trellis_db_for(&flow)).args(["--compress", "--input"]).arg(&best_design_out).arg("--bit").arg(&bit_path);
        }
        "machxo2" => {
            lattice_parts::prepare_machxo_config(&choice, &best_design_out, &best.json, &merged, &mut pc)
                .map_err(|why| Stop::BuildFailed(Box::new(rep.clone()), why))?;
            pc.arg("--db").arg(tc.trellis_db_for(&flow)).arg("--input").arg(&best_design_out).arg("--bit").arg(&bit_path);
        }
        _ => {
            pc.arg("pack").arg(&best_design_out).arg(&bit_path);
        }
    }
    let _ = fs::remove_file(&bit_path);
    let post_v = out_dir.join("post_pnr.v");
    let formal_limit = env_secs("FPGAFLOW_FORMAL_TIMEOUT", 3600);
    let tx = ctx.tx;
    let mut post_json_txt = String::new();
    let mut sim_model_read = String::new();
    let mut formal_lib = String::new();
    let mut separate = None;
    let mut route_notes = Vec::new();
    let proof_expired = AtomicBool::new(false);
    let fast_proof = std::thread::scope(|scope| -> Result<Option<StepResult>, Stop> {
        // Packing only consumes the selected configuration. Run it while we
        // prepare the routed netlist, then validate the image before simulation.
        let pack_dir=&out_dir;
        let routed_image=cv.is_some().then(||(best_design_out.clone(),bit_path.clone()));
        let artix=xc7.as_ref();
        let pack = scope.spawn(move || {
            let worker = Ctx { tx, repaint: &|| {}, cancel };
            if let Some((image,path))=routed_image {
                fs::copy(image,path).map_err(|err|Stop::Refused(format!("Cannot save Mistral image: {err}")))?;
                return Ok(ProcOutcome{end:ProcEnd::Exited(0),output:"RBF emitted by nextpnr-mistral.".into()});
            }
            if let Some(tools)=artix { return tools.pack_checked(&worker, pack_dir); }
            if let Some(packer) = gowin_packer {
                return packer.run(&worker);
            }
            worker.run(pc, Some(Duration::from_secs(600)))
        });
        let prepared = if xc7.is_some() {
            artix7::prepare_netlist(&best.json, &top_name, &out_dir, &mut rep.utilization, &mut notes)
        } else if cv.is_some() {
            fs::read(&best.json).and_then(|data| {
                fs::write(out_dir.join("post_pnr.json"), &data)?;
                Ok(cyclonev::netlist::prepare(&data, &out_dir))
            })
        } else if gm.is_some() {
            fs::read(&best.json).and_then(|data| {
                fs::write(out_dir.join("post_pnr.json"), &data)?;
                Ok(gatemate::netlist::prepare(&data, &out_dir, &merged, &dev.device, (req.freq == 10.0).then_some(cfg_clk.as_str()), &mut notes))
            })
        } else if gw.is_some() {
            gowin::prepare_netlist(&best.json, &out_dir, &mut notes, &best_log_txt)
        } else {
            prepare_winning_netlist(&best.json, &out_dir, machxo)
        }.map_err(|e| {
            let why = format!("Could not save the selected netlist: {e}");
            rep.notes = vec![why.clone()];
            Stop::BuildFailed(Box::new(rep.clone()), why)
        })?;
        post_json_txt = match prepared {
            Ok(text) => text,
            Err(e) => {
                notes.push(format!("Post-route netlist could not be prepared for the checks: {}", e));
                String::new()
            }
        };
        if gm.is_some() && post_json_txt.contains(r#""type":"CC_PLL""#) {
            notes.push("GateMate static 10 to 50 MHz PLL. Simulation uses an ideal 5x clock. Lock, jitter, startup and phase behavior are unverified.".into());
        }
        sim_model_read = simulation_models(&flow, &yfam, &post_json_txt);
        formal_lib = sim_model_read.replace("io_stubs.v", "-DFPGAFLOW_FORMAL io_stubs.v");
        let netlist_ready = models_ready && !post_json_txt.is_empty();
        let formal_ready = gold_ready && netlist_ready;
        let _ = tx.send(BuildEvent::Progress(BuildProgress::Checking {
            simulation: checks_wanted && netlist_ready,
            formal: formal_ready,
        }));
        if formal_ready {
            ctx.log("Checking register transitions and outputs alongside simulation…");
            // GateMate and Cyclone V separate their pads together with their memories.
            let blocks = (cv.is_some() || gm.is_some()) && cyclonev::ram_proof::needed(&post_json_txt);
            if tristate.floating != Default::default() && !blocks {
                separate = tristate::separate(&out_dir, &top_name, &formal_lib, &post_json_txt);
            }
        }
        let proof = formal_ready.then(|| scope.spawn(|| {
            let worker = Ctx { tx, repaint: &|| {}, cancel };
            let limit = transition_limit(formal_limit, &post_json_txt);
            let begun = Instant::now();
            let split = (cv.is_some() || gm.is_some())
                && (cyclonev::ram_proof::needed(&post_json_txt) || cyclonev::pad::needed(&post_json_txt));
            let mut result = if split {
                cyclonev::ram_proof::prove(tc, &worker, &out_dir, &top_name, &formal_lib, &post_json_txt, limit)
                    // Without memories the other proofs can still decide.
                    .map(|step| step.filter(|step| step.state == "pass" || separate.is_none()))
            } else {
                Ok(None)
            };
            if let (Ok(None), Some(pins)) = (&result, &separate) {
                let left = limit.saturating_sub(begun.elapsed());
                result = transition::prove(tc, &worker, &pins.dir, &top_name, &formal_lib, &pins.post, left);
                let _ = fs::copy(pins.dir.join("formal.log"), out_dir.join("formal.log"));
                if let Ok(Some(step)) = &mut result {
                    if step.state == "pass" { pins.describe(&mut step.line); }
                }
            } else if !split {
                result = transition::prove(tc, &worker, &out_dir, &top_name, &formal_lib, &post_json_txt, limit);
            }
            for file in ["normalized_gold.json", "normalized_gate.json", "transition_comb.json", "transition_gold.json", "transition_gate.json"] {
                let _ = fs::remove_file(out_dir.join(file));
            }
            let _ = tx.send(BuildEvent::Progress(BuildProgress::ProofReady));
            if begun.elapsed() >= limit {
                proof_expired.store(true, Ordering::Relaxed);
                // This proof reports a lack of time like a difference between the blocks.
                if split && matches!(&result, Ok(Some(step)) if step.state == "unproven") {
                    result = Ok(Some(proof_timed_out(limit.as_secs())));
                }
            }
            result
        }));
        // Preserve the named signals for interactive debugging. The automatic
        // comparator observes only the ports, so omit dead aliases in its copy.
        let netlist = (checks_wanted && netlist_ready).then(|| scope.spawn(|| {
            let worker = Ctx { tx, repaint: &|| {}, cancel };
            let mut gc = tc.standalone_cmd(&synth_exe);
            let mut script = post_route_model_script(&top_name, &sim_model_read);
            // Export exactly the flattened gate model from this invocation.
            // The verifier sees the selected routed model in every objective.
            // Reused builds retain the full Icarus check.
            // Skip models with carry chains, RAM, or ECP5 floating
            // pad tests. They need event simulation, so avoid the export.
            let lattice = taken.is_none() && hdl_vhd.is_empty()
                && match flow.as_str() {
                    "ice40" => routing_resources == routing::Resources::Logic
                        && !post_json_txt.contains("ICESTORM_RAM"),
                    "machxo2" => matches!(routing_resources, routing::Resources::MachXo { block_ram: false, .. })
                        && !post_json_txt.contains("CCU2") && !post_json_txt.contains("DPRAM"),
                    "nexus" => routing_resources == routing::Resources::Logic
                        && !post_json_txt.contains("CCU2") && !post_json_txt.contains("NX_EBR"),
                    _ => false,
                };
            let clocked = (xc7.is_some() || gw.is_some() || lattice) && clocked::eligible(
                &compared, &cfg_clk, &hdl_v, post_json_txt.len(),
            );
            if clocked && lattice {
                // Exclude unused library black boxes. Every cell in the
                // flattened top still has to pass the synchronous model checks.
                script.push_str(&format!("; select __gate_{top_name}; write_json -selected check_gates.json"));
            } else if clocked {
                script.push_str("; write_json check_gates.json");
            }
            gc.current_dir(&out_dir).args(["-q", "-p", &script]);
            let o = worker.run(gc, Some(Duration::from_secs(1800)))?;
            let _ = fs::write(out_dir.join("post_pnr_v.log"), &o.output);
            if o.success() && !check_ports.inouts.is_empty() {
                for name in ["post_pnr.v", "gate_check.v"] {
                    let path = out_dir.join(name);
                    if let Some(text) = fs::read_to_string(&path).ok().and_then(|t| tristate::separate_registers(&t)) {
                        fs::write(&path, text).map_err(|e| Stop::Refused(format!("Cannot write {name}: {e}")))?;
                    }
                }
            }
            if !o.success() || !post_v.is_file() || !out_dir.join("gate_check.v").is_file()
                || dev.check == "no" || tc.vvp.is_none()
            {
                return Ok(None);
            }
            let Some(iv) = &tc.iverilog else { return Ok(None) };
            // The comparator can compile as soon as the gate model exists.
            // Running the resulting program still requires a valid bitstream.
            let started = Instant::now();
            let model = if clocked {
                let path = out_dir.join("check_gates.json");
                let model = clocked::Model::load(
                    &path, &format!("__gate_{top_name}"), &compared, &cfg_clk, reset_cycles,
                );
                let _ = fs::remove_file(path);
                model.map(Box::new)
            } else {
                None
            };
            let check = compile_post_pnr_check(
                tc, &worker, iv, &out_dir, &src_dir, &hdl_v, &top_name, &cfg_clk,
                &compared, &post_json_txt, reset_cycles, model, taken,
            )?;
            Ok::<_, Stop>(Some((started, check)))
        }));

        let po = pack.join().map_err(|_| Stop::Refused("Bitstream packing worker failed".into()))??;
        let _ = fs::write(out_dir.join("pack.log"), &po.output);
        let bit_len = fs::metadata(&bit_path).map(|m| m.len()).unwrap_or(0);
        if !po.success() || bit_len < 64 {
            let why = match &po.end {
                ProcEnd::Exited(0) if bit_len == 0 => "no image produced, see pack.log".into(),
                ProcEnd::Exited(0) => format!("incomplete image of {bit_len} bytes, see pack.log"),
                ProcEnd::Exited(rc) => format!("exit status {}", rc),
                ProcEnd::SpawnFailed(e) => format!("could not start: {}", e),
                ProcEnd::TimedOut => "timed out".into(),
                ProcEnd::Cancelled => "cancelled".into(),
            };
            ctx.log(format!("Bitstream packing failed ({}).", why));
            for l in po.output.lines().filter(|l| !l.trim().is_empty()).take(6) {
                ctx.log(format!("  {}", l.trim()));
            }
            rep.notes = vec![format!("Bitstream packing failed ({})", why)];
            return Err(Stop::BuildFailed(Box::new(rep.clone()), "bitstream packing failed".into()));
        }
        if flow == "machxo2" {
            lattice_parts::check_machxo_image(&choice.part, &bit_path)
                .map_err(|why| Stop::BuildFailed(Box::new(rep.clone()), why))?;
        }
        if gm.is_some() && choice.part=="CCGM1A2" {
            let count = gatemate::check_a2(&bit_path).map_err(|why| {
                rep.notes = vec![why.clone()];
                Stop::BuildFailed(Box::new(rep.clone()), why)
            })?;
            notes.push(format!("Checked both CCGM1A2 configuration paths and header/data CRCs for {count} commands."));
        }
        if gowin_untimed {
            let checked = gowin::check_untimed_image(&bit_path, &dev.die).map_err(|error| {
                let why = format!("Gowin bitstream check failed for {}. {error}", choice.part);
                ctx.log(why.clone());
                rep.notes = vec![why.clone()];
                Stop::BuildFailed(Box::new(rep.clone()), why)
            })?;
            ctx.log(checked.clone());
            notes.push(checked);
        }
        let sha256 = crate::chipdb::sha256_file(&bit_path).unwrap_or_default();
        ctx.log(format!(
            "Bitstream: {} ({}, sha256 {}…)",
            bit_path.file_name().unwrap_or_default().to_string_lossy(),
            human_size(bit_len),
            &sha256[..8.min(sha256.len())]
        ));
        rep.build_ok = true;
        rep.sha256 = sha256;
        rep.bitstream = Some(bit_path.clone());
        if xc7.is_some() {
            ctx.log(po.output.trim());
            notes.push("Bitstream readback matched the generated configuration frames.".into());
        }

        // ---- 8. timing
        ctx.stage("timing");
        let mut final_fmax = best_mhz.unwrap_or(0.0);
        let mut timing_source = if cv.is_some() { "Experimental Mistral estimate without speed-grade modeling".into() }
            else if gm.is_some() { "nextpnr-himbaechel GateMate estimate".into() }
            else if xc7.is_some() { "OpenXC7 nextpnr-xilinx estimate".into() }
            else { format!("nextpnr-{} static timing analysis", flow) };
        if product_input.is_some() && !untimed_oreg {
            timing_source = "nextpnr-gowin estimate with registered multiplier allowance".into();
        }
        if untimed_oreg {
            rep.timing_state = "not run".into();
            timing_source = "No validated GW5A-25A MULTALU27X18 output register timing".into();
            ctx.log(format!("Timing unavailable. {timing_source}."));
        } else if gowin_untimed {
            rep.timing_state = "not run".into();
            timing_source = format!("No verified delay table for {}", choice.part);
            if compare_models {
                if let Some(rows) = gowin::comparison::parse(&dev.die, &choice.part, &best_log_txt) {
                    rep.unverified_gowin_models = rows;
                } else {
                    notes.push("No complete model comparison. A single clock with an internal timing path is required.".into());
                }
            } else if !missing_product_delays {
                notes.push("Update the Gowin router to compare hypothetical timing models.".into());
            }
            ctx.log(format!("Timing unavailable. {timing_source}."));
        } else if missing_product_delays && !hold_violation {
            rep.timing_state = "not run".into();
            timing_source = format!("Missing {} multiplier delays", dev.die);
            ctx.log(format!("Timing unavailable. {timing_source}."));
        } else if dev.timer == "no" {
            rep.timing_state = "not run".into();
            notes.push(format!("Timing not run: no timing data for {}", dev.device));
            ctx.log(format!("Timing: not run (no timing data for {})", dev.device));
        } else {
            if let Some((mhz, report)) = &best.timer {
                final_fmax = *mhz;
                timing_source = "icetime (IceStorm timing data)".into();
                let _ = fs::write(out_dir.join("timing.txt"), report);
            } else if timer.is_some() {
                notes.push("No icetime measurement for this route. Using nextpnr's estimate.".into());
            }
            rep.timing_state = if hold_violation {
                "hold violation".into()
            } else if final_fmax <= 0.0 {
                "no clock".into()
            } else if req.freq <= 0.0 {
                notes.push("No clock target given: no timing verdict".into());
                "not run".into()
            } else if final_fmax >= req.freq {
                "met".into()
            } else {
                "missed".into()
            };
            match rep.timing_state.as_str() {
                "hold violation" => ctx.log("Timing: hold violation in nextpnr. See best.log."),
                "no clock" => ctx.log("Timing: no clocked path (no figure)"),
                "met" => ctx.log(format!("Timing: {:.2} MHz (target {:.2} MHz) — met", final_fmax, req.freq)),
                "missed" => ctx.log(format!(
                    "Timing: {:.2} MHz (target {:.2} MHz) — MISSED",
                    final_fmax, req.freq
                )),
                _ => ctx.log(format!("Timing: {:.2} MHz (no target)", final_fmax)),
            }
            ctx.log(format!("  source: {}", timing_source));
            let clocks = parse_pnr_clocks(&best_log_txt);
            if clocks.len() > 1 {
                ctx.log(format!(
                    "  nextpnr per clock: {}",
                    clocks.iter().map(|(n, f)| format!("{} {:.2} MHz", n, f)).collect::<Vec<_>>().join(", ")
                ));
            }
        }
        rep.fmax = final_fmax;
        rep.timing_source = timing_source;
        let _ = tx.send(BuildEvent::Progress(BuildProgress::Timing {
            state: rep.timing_state.clone(), mhz: rep.fmax, target: rep.target_mhz,
        }));

        route_notes = notes[notes_before_routing..].to_vec();

        // ---- 9. collect the compiled checker after packing and timing
        let compiled = match netlist {
            Some(task) => task.join().unwrap_or(Ok(None))?,
            None => None,
        };

        // ---- 10. simulation check: RTL against the post-route netlist
        ctx.stage("check");
        if req.no_check {
            notes.push("Simulation check skipped: --no-check".into());
            rep.check_line = "Simulation: not run (--no-check)".into();
            ctx.log("Simulation check: skipped (--no-check)");
        } else if dev.check == "no" {
            notes.push(format!("Simulation check not run: no functional check exists for {}", dev.family));
            rep.check_line = format!("Simulation: not run (not available for {})", dev.family);
            ctx.log(format!("Simulation check: not available for {}", dev.family));
        } else if tc.iverilog.is_none() || tc.vvp.is_none() {
            notes.push("Simulation check not run: Icarus Verilog (iverilog/vvp) is not installed".into());
            rep.check_line = "Simulation: not run (iverilog/vvp not installed)".into();
            ctx.log("Simulation check: not run (iverilog/vvp not installed)");
        } else if let (Some((t_check, program)), Some(vvp)) = (compiled, &tc.vvp) {
            let r = run_compiled_check(tc, ctx, vvp, &out_dir, program, reset_cycles)?;
            rep.check_state = r.state.into();
            rep.check_line = r.line.clone();
            if let Some(n) = r.note {
                notes.push(n);
            }
            if xc7_zero_init > 0 && rep.check_state == "fail" {
                notes.push(format!(
                    "Check reset and startup before the first mismatch. The 7-series implementation set {xc7_zero_init} unspecified register initial values to zero. The RTL simulator can see unknown values until those registers are written."
                ));
            }
            ctx.log(format!("  {} ({:.1} s)", r.line, t_check.elapsed().as_secs_f64()));
        } else {
            notes.push("Simulation check not run: the post-route netlist could not be written".into());
            rep.check_line = "Simulation: not run (no post-route netlist)".into();
            ctx.log(format!(
                "Simulation check: not run (post-route netlist failed, see {})",
                out_dir.join("post_pnr_v.log").display()
            ));
        }

        let _ = tx.send(BuildEvent::Progress(BuildProgress::Simulation {
            state: rep.check_state.clone(), line: rep.check_line.clone(),
        }));
        ctx.stage("formal");
        match proof {
            Some(task) => task.join().unwrap_or(Ok(None)),
            None => Ok(None),
        }
    })?;
    if ctx.cancelled() { return Err(Stop::Cancelled); }

    // ---- 11. formal check: synthesized netlist against the post-route netlist
    if req.no_check {
        notes.push("Formal check skipped: --no-check".into());
        rep.formal_line = "Formal: not run (--no-check)".into();
        ctx.log("Formal: skipped (--no-check)");
    } else if req.no_formal {
        notes.push("Formal check skipped: --no-formal".into());
        rep.formal_line = "Formal: not run (--no-formal)".into();
        ctx.log("Formal: skipped (--no-formal)");
    } else if dev.formal == "no" {
        notes.push(format!("Formal check not run: no formal check exists for {}", dev.family));
        rep.formal_line = format!("Formal: not run (not available for {})", dev.family);
        ctx.log(format!("Formal: not available for {}", dev.family));
    } else if rep.check_state == "fail" {
        notes.push("Formal check skipped: the simulation check already failed".into());
        rep.formal_line = "Formal: not run (the simulation check failed)".into();
        ctx.log("Formal: skipped (the simulation check already failed)");
    } else if !gold_ready || post_json_txt.is_empty() {
        notes.push("Could not prepare netlists for formal verification".into());
        rep.formal_line = "Formal: netlist preparation failed".into();
        ctx.log(&rep.formal_line);
    } else if let Some(proof) = fast_proof {
        rep.formal_state = proof.state.into();
        rep.formal_line = proof.line;
        notes.extend(proof.note);
        ctx.log(&rep.formal_line);
    } else if proof_expired.load(Ordering::Relaxed) && ["FPGAFLOW_GW_SP9", "NX_EBR", "OXIDE_EBR"].iter()
        .any(|cell| post_json_txt.contains(&format!(r#""type":"{cell}""#))) {
        // No other proof exists for these memories.
        let proof = proof_timed_out(transition_limit(formal_limit, &post_json_txt).as_secs());
        rep.formal_state = proof.state.into();
        rep.formal_line = proof.line;
        notes.extend(proof.note);
        ctx.log(&rep.formal_line);
    } else if flow == "gowin" && post_json_txt.contains(r#""type":"FPGAFLOW_GW_SP9""#) {
        rep.formal_state = "unproven".into();
        rep.formal_line = "Formal: could not prove the Gowin memory mapping and surrounding logic".into();
        ctx.log(&rep.formal_line);
    } else if flow == "nexus" && (post_json_txt.contains(r#""type":"NX_EBR""#)
        || post_json_txt.contains(r#""type":"OXIDE_EBR""#)) {
        // The induction library has no behavioural model for these memories.
        // An opaque cell must never stand in for a failed memory proof.
        rep.formal_state = "unproven".into();
        rep.formal_line = "Formal: could not prove the Nexus memory mapping and surrounding logic".into();
        ctx.log(&rep.formal_line);
    } else {
        ctx.log("Formal: checking synthesized and post-route netlists with sequential induction…");
        let t_formal = Instant::now();
        let prep = format!(
            "read_json synth_formal.json; design -stash s; design -copy-from s -as gold {top}; {lib}; hierarchy -top gold; proc; flatten; opt_expr; opt_clean; splitnets; design -stash g; read_json post_route.json; hierarchy -auto-top; rename -top gate; design -stash p; design -copy-from p -as gate gate; {lib}; hierarchy -top gate; proc; flatten; opt_expr; opt_clean; splitnets; design -copy-from g -as gold gold;",
            lib = formal_lib,
            top = top_name
        );
        let eq_script = format!(
            "{} equiv_make -inames gold gate equiv; hierarchy -top equiv; async2sync; equiv_simple -undef; equiv_induct -seq 2; equiv_status -assert",
            prep
        );
        let formal_dir = separate.as_ref().map_or(&out_dir, |pins| &pins.dir);
        let mut fc = tc.standalone_cmd(&synth_exe);
        fc.current_dir(formal_dir).args(["-q", "-p", &eq_script]);
        let limit = formal_limit;
        let o = ctx.run(fc, Some(limit))?;
        let _ = fs::write(out_dir.join("formal.log"), &o.output);
        let mut r = classify_formal(&o.end, &o.output, limit.as_secs());
        if lacks_memory_model(&o.output) && proof_expired.load(Ordering::Relaxed) {
            // The first proof knows memories. It did not fail, it had too little time.
            r = proof_timed_out(transition_limit(formal_limit, &post_json_txt).as_secs());
        }
        if let Some(pins) = separate.as_ref().filter(|_| r.state == "pass") {
            pins.describe(&mut r.line);
        }
        if r.state == "unproven" {
            // The proof is inconclusive: search for a real difference from power-up, bounded.
            let cycles = env_secs("FPGAFLOW_FORMAL_BMC_CYCLES", 10).as_secs().clamp(1, 1000);
            let bmc_limit = env_secs("FPGAFLOW_FORMAL_BMC_TIMEOUT", 180);
            ctx.log(format!(
                "  Proof inconclusive; searching for a counterexample ({} cycles from power-up)…",
                cycles
            ));
            // `sat` takes an undefined level for 0 unless it models such levels, which costs time. So compare every
            // level first. A difference counts only where the synthesized netlist defines the level.
            let begun = Instant::now();
            let search = |levels: BmcLevels| {
                let left = bmc_limit.saturating_sub(begun.elapsed()).max(Duration::from_secs(1));
                let mut bc = tc.standalone_cmd(&synth_exe);
                bc.current_dir(formal_dir).args(["-p", &format!("{prep} {}", bmc_script(levels, cycles, left.as_secs().max(1)))]);
                ctx.run(bc, Some(left + Duration::from_secs(30)))
            };
            let mut b = search(BmcLevels::All)?;
            if classify_bmc(&b.end, &b.output) == Some(true) {
                b = search(BmcLevels::Defined)?;
            }
            let _ = fs::write(out_dir.join("formal_bmc.log"), &b.output);
            match classify_bmc(&b.end, &b.output) {
                Some(true) => {
                    r = StepResult {
                        state: "fail",
                        line: format!(
                            "Formal: the post-route netlist differs from the synthesized netlist within {} cycles from power-up (counterexample in formal_bmc.log)",
                            cycles
                        ),
                        note: Some("Formal check failed: a counterexample was found (formal_bmc.log)".into()),
                    };
                }
                Some(false) => {
                    r.line = format!("{}; no difference within {} cycles from power-up", r.line, cycles);
                }
                None => {
                    r.line = format!("{}; {}", r.line, bmc_problem(&b.end, &b.output, bmc_limit.as_secs()));
                }
            }
        }
        rep.formal_state = r.state.into();
        rep.formal_line = r.line.clone();
        if let Some(n) = r.note {
            notes.push(n);
        }
        ctx.log(format!("  {} ({:.1} s)", r.line, t_formal.elapsed().as_secs_f64()));
    }

    // ---- 12. report
    for cand in [
        "design.bin", "design.asc", "design.bit", "design.config", "design.jed", "design.fasm", "synth.json",
        "design.rbf", "pins.qsf", "pins.ccf", "design.fs", "pins.cst", "route_input.json", "post_pnr.json", "post_pnr.v", "pins.xdc", "route.report.json",
    ] {
        if let Ok(m) = fs::metadata(out_dir.join(cand)) {
            rep.artifacts.push(ArtifactInfo {
                name: cand.into(),
                size: m.len(),
            });
        }
    }
    let bit_str = bit_path.display().to_string();
    let (prog_sram, prog_flash) = match flow.as_str() {
        "artix7" | "spartan7" | "kintex7" | "zynq7" | "gowin" | "gatemate" | "cyclonev" => (String::new(), String::new()),
        "ice40" => (format!("iceprog -S \"{}\"", bit_str), format!("iceprog \"{}\"", bit_str)),
        "ecp5" => (format!("ecpprog -S \"{}\"", bit_str), format!("ecpprog \"{}\"", bit_str)),
        _ => (
            format!("openFPGALoader \"{}\"", bit_str),
            format!("openFPGALoader -f \"{}\"", bit_str),
        ),
    };
    rep.prog_sram = prog_sram;
    rep.prog_flash = prog_flash;
    rep.notes = notes;
    if let Some(mut key) = key {
        key.route_notes = route_notes;
        let timers_ok = timer.is_none() || results.iter().all(|seed| seed.timer.is_some());
        if timers_ok && ok_seeds.len() + rep.reused_seeds.len() == n_seeds as usize {
            let _ = reuse::remember(key, &rep, best.seed, routing_resources);
        }
    }
    Ok(finish_report(ctx, rep, t_start))
}

fn finish_report<R: Fn()>(ctx: &Ctx<'_, R>, mut rep: BuildReport, t_start: Instant) -> BuildReport {
    rep.elapsed_s = t_start.elapsed().as_secs_f64();
    let _ = write_flow_json(&rep);
    match rep.verdict() {
        Verdict::Verified => ctx.log("Result: VERIFIED"),
        Verdict::Unverified => ctx.log(format!(
            "Result: BUILT, NOT FULLY VERIFIED ({})",
            rep.verdict_reasons().join("; ")
        )),
        Verdict::Failed => ctx.log(format!("Result: FAILED ({})", rep.verdict_reasons().join("; "))),
    }
    rep
}

/// Tie the same pins that have a pull-up or pull-down in the simulator.
/// The macros in io_stubs.v describe one scalar input each.
fn stub_unrouted_defaults(machxo: bool) -> HashMap<String, Vec<(String, &'static str)>> {
    let mut out: HashMap<String, Vec<(String, &'static str)>> = HashMap::new();
    // The packed RAM model lives in Yosys ice40/cells_sim.v. Its pu/pd
    // functions give only the two clock enables a pull-up.
    let ram = out.entry("ICESTORM_RAM".to_owned()).or_default();
    for pin in ["RCLK", "RCLKE", "RE", "WCLK", "WCLKE", "WE"] {
        ram.push((pin.to_owned(), if pin.ends_with("CLKE") { "1" } else { "0" }));
    }
    for (bus, width) in [("RADDR", 11), ("WADDR", 11), ("MASK", 16), ("WDATA", 16)] {
        ram.extend((0..width).map(|i| (format!("{bus}_{i}"), "0")));
    }
    let mut module = "";
    for line in IO_STUBS_V.lines() {
        let line = line.trim_start();
        if let Some(rest) = line.strip_prefix("module ") {
            module = rest.split(['(', ' ']).next().unwrap_or("");
        } else if line.starts_with("endmodule") {
            module = "";
        } else if !module.is_empty() {
            for call in line.split("`FPGA_").skip(1) {
                let Some((kind, args)) = call.split_once('(') else { continue };
                let Some((pin, _)) = args.split_once(')') else { continue };
                let value = match kind {
                    "PD" => "0",
                    "PU" => "1",
                    "TRELLIS" => if machxo { "0" } else { "1" },
                    _ => continue,
                };
                out.entry(module.to_owned()).or_default().push((pin.trim().into(), value));
            }
        }
    }
    out
}

fn post_route_model_script(top: &str, lib: &str) -> String {
    // Discard unused logic once per primitive before flattening thousands
    // of instances. Protect named wires for waveform inspection, leave
    // existing keep attributes intact and exclude the routed top.
    let prepare = format!(
        "proc; select -set debug_names w:* w:$* %d a:keep %d {top} %d; \
         setattr -set keep 1 @debug_names; opt_clean * {top} %d; \
         setattr -unset keep @debug_names; select -unset debug_names"
    );
    // Write the interactive model before removing aliases or changing names.
    // The private comparator needs only the port names. Let Yosys allocate
    // short, collision-free names for internal wires to reduce Icarus parse
    // time on flattened hierarchies. rename -hide excludes module ports.
    // The bundled writer can use four-state lookup primitives for the
    // comparator. Older writers ignore the scratchpad key.
    format!(
        "read_json post_route.json; hierarchy -auto-top; rename -top {top}; {lib}; \
         hierarchy -top {top}; setattr -mod -unset whitebox *; setattr -mod -unset lib_whitebox *; \
         {prepare}; flatten -noscopeinfo; opt -fast; write_verilog -noattr post_pnr.v; \
         clean -purge; rename -hide w:*; rename -top __gate_{top}; \
         scratchpad -set fpgaflow.sim_luts 1; write_verilog -noattr gate_check.v"
    )
}

fn simulation_models(flow: &str, yfam: &str, post_json_txt: &str) -> String {
    let ice40_needs_hard_sim = post_json_txt.contains("ICESTORM_RAM")
        || post_json_txt.contains("SB_RAM")
        || post_json_txt.contains("SB_MAC")
        || post_json_txt.contains("SB_PLL")
        || post_json_txt.contains("SB_SPRAM");
    match flow {
        "artix7" | "spartan7" | "kintex7" | "zynq7" => {
            let mut libs = "read_verilog -defer -overwrite +/xilinx/cells_sim.v".to_string();
            if post_json_txt.contains("FPGAFLOW_X7_BRAM") { libs.push_str(" artix7_ram.v"); }
            if post_json_txt.contains("IBUFDS") { libs.push_str(" artix7_clock.v"); }
            libs
        }
        "gatemate" => {
            let mut lib="read_verilog -defer -overwrite +/gatemate/cells_sim.v".to_string();
            if post_json_txt.contains("CC_BRAM_") {lib.push_str(" gatemate_ram.v");}
            if post_json_txt.contains(r#""type":"CC_PLL""#) {lib.push_str("; read_verilog -lib +/gatemate/cells_bb.v");}
            lib
        },
        "cyclonev" => { let mut lib = "read_verilog -overwrite +/intel_alm/common/alm_sim.v +/intel_alm/common/dff_sim.v +/intel_alm/common/misc_sim.v; setattr -mod -unset whitebox *; setattr -mod -unset lib_whitebox *".to_string();
            if cyclonev::ram_proof::needed(post_json_txt) {lib.push_str("; read_verilog -defer -overwrite cyclonev_ram.v");}
            lib
        },
        "gowin" => {
            let mut libs = "read_verilog -defer -overwrite +/gowin/cells_sim.v".to_string();
            if post_json_txt.contains("FPGAFLOW_GW_SP9") { libs.push_str(" gowin_sp9.v"); }
            if post_json_txt.contains(r#""type":"IOBUF""#) { libs.push_str(" gowin_iobuf.v"); }
            libs
        }
        "ice40" if !ice40_needs_hard_sim => "read_verilog -overwrite io_stubs.v".to_string(),
        // Elaborate only instantiated models. Otherwise Yosys expands a
        // 16,384-word reset loop in SB_SPRAM256KA even on LP1K designs.
        "ice40" => "read_verilog -defer -overwrite -DICE40_SIM +/ice40/cells_sim.v; read_verilog -overwrite io_stubs.v".to_string(),
        "ecp5" => "read_verilog -overwrite +/ecp5/cells_sim.v; read_verilog -overwrite io_stubs.v".to_string(),
        "machxo2" => format!(
            "read_verilog -overwrite +/lattice/cells_sim_{}.v; read_verilog -overwrite -DFPGAFLOW_MACHXO io_stubs.v",
            yfam
        ),
        _ => "read_verilog -overwrite +/lattice/cells_sim_nexus.v; read_verilog -overwrite -DFPGAFLOW_NEXUS io_stubs.v".to_string(),
    }
}

/// Save the winning seed unchanged for Studio while preparing its private
/// verification copy from the same bytes. An export failure fails the build.
/// A preparation failure still allows an unverified bitstream, as before.
fn prepare_winning_netlist(source: &Path, dir: &Path, machxo: bool) -> std::io::Result<Result<String, String>> {
    let data = fs::read(source)?;
    std::thread::scope(|scope| {
        let save = || fs::write(dir.join("post_pnr.json"), &data);
        let worker = std::thread::Builder::new().spawn_scoped(scope, save);
        let checked = serde_json::from_slice(&data)
            .map_err(|e| format!("{}: {e}", source.display()))
            .and_then(|v| tie_unrouted_inputs(v, &dir.join("post_route.json"), machxo, true))
            .map(|(_, text)| text);
        match worker {
            Ok(task) => task.join().map_err(|_| std::io::Error::other("Netlist export worker failed"))??,
            Err(_) => save()?,
        }
        Ok(checked)
    })
}

fn read_netlist(input: &Path) -> Result<Value, String> {
    let data = fs::read(input).map_err(|e| format!("{}: {}", input.display(), e))?;
    serde_json::from_slice(&data).map_err(|e| format!("{}: {}", input.display(), e))
}

/// Writes a check netlist, connecting every cell input the tool left
/// unrouted to the constant the fabric reads there (the value the cell models in IO_STUBS_V
/// substitute for a floating input). The simulation models detect a floating input with
/// `=== 1'bz`, which the formal tools cannot evaluate, so both checks read the tied copy.
/// Return the count and the exact text written, also used for model selection.
fn tie_unrouted_inputs(mut v: Value, out: &Path, machxo: bool, routed: bool) -> Result<(usize, String), String> {
    let defaults = stub_unrouted_defaults(machxo);
    let mut tied = 0;
    if let Some(mods) = v.get_mut("modules").and_then(|m| m.as_object_mut()) {
        for m in mods.values_mut() {
            // The full physical path stays in post_pnr.json. Keep the attribute
            // key here too so Yosys assigns the same internal IDs when naming
            // the comparison model. Verification never walks the pip list.
            if routed {
                if let Some(nets) = m.get_mut("netnames").and_then(Value::as_object_mut) {
                    for net in nets.values_mut() {
                        if let Some(Value::String(route)) = net.get_mut("attributes").and_then(|a| a.get_mut("ROUTING")) {
                            route.clear();
                        }
                    }
                }
            }
            let Some(cells) = m.get_mut("cells").and_then(|c| c.as_object_mut()) else { continue };
            let mut packed_ebr = false;
            let mut packed_product = false;
            for c in cells.values_mut() {
                let ty = c.get("type").and_then(|t| t.as_str()).unwrap_or("").to_string();
                // Nexus LIFCL-17 pads include an unused low-power input. The
                // packer ties it high for ordinary digital I/O. Omit just that
                // default from the verification copy. Other modes must still
                // fail elaboration against the digital-only SEIO18 model.
                if routed && ty == "SEIO18_CORE"
                    && c["port_directions"]["DOLP"] == "input"
                    && c["connections"]["DOLP"].as_array().is_some_and(Vec::is_empty)
                    && matches!(c["parameters"]["DOLPMUX"].as_str(), Some("1 " | "1"))
                {
                    c["port_directions"].as_object_mut().unwrap().remove("DOLP");
                    c["connections"].as_object_mut().unwrap().remove("DOLP");
                    c["parameters"].as_object_mut().unwrap().remove("DOLPMUX");
                }
                if ty == "MULT18_CORE" && routed {
                    packed_product = true;
                    continue;
                }
                if ty == "OXIDE_EBR" && routed {
                    packed_ebr = true;
                    continue;
                }
                if ty == "DP16KD" && routed {
                    if let Some((ram, count)) = ecp5_ram::convert(c, true) {
                        *c = ram;
                        tied += count;
                    }
                    continue;
                }
                if ty == "ICESTORM_DSP" && routed {
                    if let Some(product) = hard_blocks::unpack_product(c).or_else(|| hard_blocks::unpack_mac(c)) {
                        *c = product;
                    }
                    continue;
                }
                if ty == "TRELLIS_COMB" {
                    let connected = |pin: &str| {
                        c.get("connections")
                            .and_then(|x| x.get(pin))
                            .and_then(|x| x.as_array())
                            .map(|a| !a.is_empty())
                            .unwrap_or(false)
                    };
                    if connected("FXA") || connected("FXB") {
                        if let Some(p) = c.get_mut("parameters").and_then(|p| p.as_object_mut()) {
                            p.insert("FPGAFLOW_L6".into(), serde_json::json!("1"));
                        }
                    }
                }
                let Some(pins) = defaults.get(&ty) else { continue };
                let Some(obj) = c.as_object_mut() else { continue };
                let conns = obj.entry("connections").or_insert_with(|| serde_json::json!({}));
                let mut added = Vec::new();
                if let Some(cm) = conns.as_object_mut() {
                    for (pin, k) in pins {
                        let empty = cm.get(pin).and_then(|x| x.as_array()).map(|a| a.is_empty()).unwrap_or(true);
                        if empty {
                            cm.insert(pin.clone(), serde_json::json!([k]));
                            added.push(pin.clone());
                            tied += 1;
                        }
                    }
                }
                let dirs = obj.entry("port_directions").or_insert_with(|| serde_json::json!({}));
                if let Some(dm) = dirs.as_object_mut() {
                    for pin in added {
                        dm.entry(pin).or_insert_with(|| serde_json::json!("input"));
                    }
                }
            }
            if packed_ebr {
                tied += nexus_ram::convert(cells).unwrap_or(0);
            }
            if packed_product {
                let _ = nexus_dsp::convert(m);
            }
        }
    }
    let text = serde_json::to_string(&v).map_err(|e| e.to_string())?;
    fs::write(out, &text).map_err(|e| e.to_string())?;
    Ok((tied, text))
}

/// Writes flow.json (the same shape the Python CLI writes) next to the bitstream.
fn write_flow_json(rep: &BuildReport) -> std::io::Result<()> {
    let mut targets = serde_json::Map::new();
    if rep.target_mhz > 0.0 {
        targets.insert("clock".into(), serde_json::json!(rep.target_mhz));
    }
    let mut v = serde_json::json!({
        "build": if rep.build_ok { "ok" } else { "failed" },
        "device": rep.device,
        "part": rep.part,
        "package": rep.package,
        "bitstream": rep.bitstream.as_ref().map(|p| p.display().to_string()),
        "sha256": rep.sha256,
        "timing": {
            "fmax": if rep.fmax > 0.0 { Some(rep.fmax) } else { None },
            "state": rep.timing_state,
            "source": rep.timing_source,
            "targets": targets,
        },
        "check": { "state": rep.check_state, "line": rep.check_line },
        "formal": { "state": rep.formal_state, "line": rep.formal_line },
        "utilization": rep.utilization.iter().map(|u| serde_json::json!({"name": u.name, "used": u.used, "total": u.total, "pct": u.pct})).collect::<Vec<_>>(),
        "optimization": rep.optimization,
        "placement_input": if rep.artifacts.iter().any(|a| a.name == "route_input.json") {
            "route_input.json"
        } else { "synth.json" },
        "selected_seed": rep.selected_seed,
        "seeds": rep.seeds.iter().map(|s| serde_json::json!({"seed": s.seed, "rc": s.rc, "seconds": s.seconds, "mhz": s.mhz, "routing": s.routing})).collect::<Vec<_>>(),
        "notes": rep.notes,
        "verdict": rep.verdict().label(),
        "elapsed_s": rep.elapsed_s,
        "reused": rep.reused,
        "synthesis_reused": rep.synthesis_reused,
        "reused_seeds": rep.reused_seeds,
        "verification_reused": rep.verification_reused,
        "implementation_reused": rep.implementation_reused,
    });
    if let Some(scope) = &rep.scope {
        v["scope"] = serde_json::json!(scope);
    }
    if let Some(program) = &rep.program {
        v["program"] = serde_json::json!(program);
    }
    if !rep.unverified_gowin_models.is_empty() {
        v["unverified_gowin_models"] = serde_json::json!(rep.unverified_gowin_models);
    }
    let txt = serde_json::to_string_pretty(&v).unwrap_or_default();
    let tmp = rep.out_dir.join("flow.json.tmp");
    fs::write(&tmp, txt)?;
    fs::rename(&tmp, rep.out_dir.join("flow.json"))
}

/// Result of one verification step.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StepResult {
    pub state: &'static str,
    pub line: String,
    pub note: Option<String>,
}

/// Which output levels of the synthesized netlist the bounded search compares.
#[derive(Clone, Copy)]
enum BmcLevels {
    All,
    Defined,
}

/// Compares the modules `gold` and `gate` from power-up. `sat` has no model of an asynchronous reset.
fn bmc_script(levels: BmcLevels, cycles: u64, limit_s: u64) -> String {
    let (miter, sat) = match levels {
        BmcLevels::All => ("", ""),
        BmcLevels::Defined => ("-ignore_gold_x ", "-enable_undef -set-def-inputs "),
    };
    format!(
        "miter -equiv -flatten -make_assert {miter}gold gate miter; hierarchy -top miter; async2sync; \
         sat -verify -prove-asserts {sat}-set-init-zero -show-inputs -show-outputs -seq {cycles} -timeout {limit_s} miter"
    )
}

/// The bounded counterexample search run after an inconclusive proof: `Some(true)` when Yosys
/// found inputs for which the two netlists differ, `Some(false)` when none exists within the
/// searched cycles, `None` without a verdict (timeout, tool error).
pub fn classify_bmc(end: &ProcEnd, output: &str) -> Option<bool> {
    if output.contains("model found: FAIL") || output.contains("proof did fail") {
        return Some(true);
    }
    match end {
        ProcEnd::Exited(0) if output.contains("no model found: SUCCESS") => Some(false),
        _ => None,
    }
}

/// Why the bounded search has no verdict.
fn bmc_problem(end: &ProcEnd, output: &str, limit_s: u64) -> String {
    let error = output.lines().map(str::trim).find(|l| l.starts_with("ERROR"));
    // `sat` reports its own time limit as an error too.
    if *end == ProcEnd::TimedOut || output.contains("SAT solver: TIMEOUT") || error.is_some_and(|e| e.contains("time out")) {
        return format!("the bounded counterexample search gave no verdict within {limit_s} s");
    }
    format!("the bounded counterexample search stopped without a verdict: {}. See formal_bmc.log",
        error.unwrap_or("Yosys failed").trim_end_matches('.'))
}

/// The time for the proof over all states. It ends early, because the general proof follows. But that one cannot read
/// most memories, so a design with memories gets more time here.
fn transition_limit(formal_limit: Duration, post: &str) -> Duration {
    formal_limit.min(Duration::from_secs(if hard_blocks::has_memory(post) { 120 } else { 30 }))
}

fn proof_timed_out(limit_s: u64) -> StepResult {
    StepResult {
        state: "not run",
        line: format!("Formal: timed out after {limit_s} s"),
        note: Some(format!(
            "Formal check timed out after {limit_s} s: not proven, not disproven. Close other programs and build again to give the proof more computing time"
        )),
    }
}

/// `equiv_make` stops at memories.
fn lacks_memory_model(output: &str) -> bool {
    output.contains("module contains memories or processes")
}

/// The formal check's verdict from Yosys' exit status and output. Only exit 0 is a pass; unproven
/// equivalence cells are a failure; anything else means the check could not run.
pub fn classify_formal(end: &ProcEnd, output: &str, limit_s: u64) -> StepResult {
    match end {
        ProcEnd::Exited(0) => StepResult {
            state: "pass",
            line: "Formal: synthesized and post-route netlists are equivalent (SAT and induction)".into(),
            note: None,
        },
        ProcEnd::Exited(_) => {
            if let Some(n) = unproven_count(output).filter(|n| *n > 0) {
                StepResult {
                    state: "unproven",
                    line: format!(
                        "Formal: inconclusive, {} equivalence cells could not be proven (synthesized vs post-route netlist)",
                        n
                    ),
                    note: Some(format!(
                        "Formal check inconclusive: {} cells could not be proven; the post-route simulation check is the evidence",
                        n
                    )),
                }
            } else {
                let err = output
                    .lines()
                    .map(str::trim)
                    .find(|l| l.starts_with("ERROR"))
                    .unwrap_or("Yosys stopped without a verdict")
                    .to_string();
                if lacks_memory_model(&err) {
                    return StepResult {
                        state: "not run",
                        line: "Formal: equivalence unverified. Yosys could not compare the remaining memories or processes.".into(),
                        note: Some("The formal model still contains memories or processes. See formal.log for the affected netlist.".into()),
                    };
                }
                StepResult {
                    state: "not run",
                    line: format!("Formal: no verdict ({})", err),
                    note: Some(format!("Formal check could not run: {}", err)),
                }
            }
        }
        ProcEnd::TimedOut => proof_timed_out(limit_s),
        ProcEnd::SpawnFailed(e) => StepResult {
            state: "not run",
            line: format!("Formal: Yosys could not start ({})", e),
            note: Some(format!("Formal check could not run: {}", e)),
        },
        ProcEnd::Cancelled => StepResult {
            state: "not run",
            line: "Formal: cancelled".into(),
            note: Some("Formal check cancelled".into()),
        },
    }
}

/// N of "Found N unproven $equiv cells".
fn unproven_count(output: &str) -> Option<u64> {
    for line in output.lines() {
        if let Some(p) = line.find("Found ") {
            let rest = &line[p + 6..];
            let num: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
            if !num.is_empty() && rest[num.len()..].trim_start().starts_with("unproven") {
                return num.parse().ok();
            }
        }
    }
    None
}

pub const CHECK_CYCLES: u32 = 2000;
/// Cycles the reset is held, then cycles before outputs are compared.
const CHECK_RESET_CYCLES: u32 = 10;
const CHECK_WARMUP_CYCLES: u32 = 16;

fn check_reset_cycles(value: Option<&str>) -> Result<u32, String> {
    let Some(value) = value.filter(|v| !v.is_empty()) else {
        return Ok(CHECK_RESET_CYCLES);
    };
    let max = CHECK_CYCLES - CHECK_WARMUP_CYCLES - 1;
    value.parse::<u32>().ok().filter(|v| *v <= max)
        .ok_or_else(|| format!("CHECK_RST must be an integer from 0 to {max} to leave time for comparison"))
}

const WEAK_CHECK_PERCENT: u128 = 25;

/// The simulation check's verdict from the testbench output.
pub fn classify_check(end: &ProcEnd, output: &str, cycles: u32) -> StepResult {
    classify_samples(end, output, cycles, None)
}

fn classify_samples(end: &ProcEnd, output: &str, cycles: u32, expected: Option<u64>) -> StepResult {
    let not_run = |why: String| StepResult {
        state: "not run",
        line: format!("Simulation: no verdict ({})", why),
        note: Some(format!("Simulation check not run: {}", why)),
    };
    match end {
        ProcEnd::Exited(_) => {}
        ProcEnd::TimedOut => return not_run("timed out".into()),
        ProcEnd::SpawnFailed(e) => return not_run(format!("vvp could not start: {}", e)),
        ProcEnd::Cancelled => return not_run("cancelled".into()),
    }
    let mut results = output.lines().filter(|l| l.trim_start().starts_with("CHECK RESULT "));
    let Some(res) = results.next() else {
        let tail = output.lines().rfind(|l| !l.trim().is_empty()).unwrap_or("no output");
        return not_run(format!("the testbench gave no result: {}", tail.trim()));
    };
    let field = |k: &str| -> Option<u64> {
        let mut values = res.split_whitespace().filter_map(|w| w.strip_prefix(k));
        let value = values.next()?.parse().ok()?;
        values.next().is_none().then_some(value)
    };
    let (Some(cmp), Some(unk), Some(mism)) = (field("compared="), field("unknown="), field("mismatches=")) else {
        return not_run("incomplete comparison counters".into());
    };
    if results.next().is_some() || field("cycles=") != Some(u64::from(cycles)) {
        return not_run("ambiguous result or incorrect cycle count".into());
    }
    if mism > 0 {
        let first = output
            .lines()
            .find(|l| l.contains("MISMATCH"))
            .map(|l| format!("; first: {}", l.trim()))
            .unwrap_or_default();
        let drives = first.contains("RTL=z ");
        return StepResult {
            state: "fail",
            line: format!(
                "Simulation: post-route netlist differs from RTL: {} mismatching output bits in {} cycles{}",
                mism, cycles, first
            ),
            note: Some(format!(
                "Simulation check failed: {mism} mismatching output bits{}",
                if drives { ". The pin drives where the source lets it float" } else { "" }
            )),
        };
    }
    if *end != ProcEnd::Exited(0) {
        return not_run("the testbench exited abnormally".into());
    }
    if let Some(total) = expected {
        if cmp.checked_add(unk) != Some(total) {
            return not_run(format!("expected {total} output samples, got {cmp} compared and {unk} unknown"));
        }
    }
    if cmp == 0 {
        return StepResult {
            state: "not run",
            line: "Simulation: no output bit was ever known (X) in the RTL simulation: nothing compared".into(),
            note: Some("Simulation check inconclusive: every output bit stayed unknown (X) in RTL".into()),
        };
    }
    let pct_unknown = u128::from(unk) * 100 / (u128::from(cmp) + u128::from(unk));
    let mut line = format!(
        "Simulation: post-route netlist matches RTL, {} cycles, 0 mismatches",
        cycles
    );
    if let Some(n) = field("floating=").filter(|n| *n > 0) {
        line.push_str(&format!(", {}% of output samples floating in both", (u128::from(n) * 100 / (u128::from(cmp) + u128::from(unk))).max(1)));
    }
    let mut note = None;
    if unk > 0 {
        line.push_str(&format!(" ({}% of output samples unknown in RTL, not compared)", pct_unknown.max(1)));
        if pct_unknown >= WEAK_CHECK_PERCENT {
            note = Some(format!(
                "Simulation check weak: {}% of output samples were unknown (X) in RTL",
                pct_unknown
            ));
        }
    }
    StepResult {
        state: "pass",
        line,
        note,
    }
}

fn configuration_input(name: &str) -> bool {
    matches!(name.to_ascii_lowercase().as_str(), "mode" | "cfg" | "config")
}

/// Self-checking testbench: the RTL and the post-route netlist side by side, the same pseudo-random
/// inputs, every output bit compared each cycle after the reset and a warm-up window.
pub fn generate_check_tb(
    top: &str,
    gate_mod: &str,
    inputs: &[(String, usize)],
    outputs: &[(String, usize)],
    clk: &str,
    cycles: u32,
) -> String {
    check_tb_with_reset(top, Some(gate_mod), inputs, outputs, clk, cycles, CHECK_RESET_CYCLES, None, None, None)
}

// Only drive complementary pins when the routed clock actually enters a
// differential buffer. A similarly named independent input remains random.
fn differential_partner(json: &str, clk: &str) -> Option<String> {
    if clk.is_empty() || !json.contains("IBUFDS") {
        return None;
    }
    let data: serde_json::Value = serde_json::from_str(json).ok()?;
    for module in data["modules"].as_object()?.values() {
        let Some(positive) = module["ports"][clk]["bits"][0].as_u64() else { continue };
        for cell in module["cells"].as_object()?.values() {
            let pins = &cell["connections"];
            if cell["type"] != "IBUFDS" || pins["I"][0].as_u64() != Some(positive) { continue; }
            let negative = pins["IB"][0].as_u64()?;
            if negative == positive { return None; }
            return module["ports"].as_object()?.iter().find(|(_, port)| {
                port["direction"] == "input" && port["bits"].as_array().is_some_and(|b| b.len()==1)
                    && port["bits"][0].as_u64() == Some(negative)
            }).map(|(name,_)| name.clone());
        }
    }
    None
}

#[allow(clippy::too_many_arguments)]
fn check_tb_with_reset(
    top: &str,
    gate_mod: Option<&str>,
    inputs: &[(String, usize)],
    outputs: &[(String, usize)],
    clk: &str,
    cycles: u32,
    reset_cycles: u32,
    notify_samples: Option<u64>,
    inverted_clock: Option<&str>,
    scope: Option<&crate::scope::instrument::Taken>,
) -> String {
    check_tb_with_pads(top, gate_mod, inputs, outputs, clk, cycles, reset_cycles,
        notify_samples, inverted_clock, None, scope)
}

#[allow(clippy::too_many_arguments)]
fn check_tb_with_pads(
    top: &str,
    gate_mod: Option<&str>,
    inputs: &[(String, usize)],
    outputs: &[(String, usize)],
    clk: &str,
    cycles: u32,
    reset_cycles: u32,
    notify_samples: Option<u64>,
    inverted_clock: Option<&str>,
    pads: Option<&CheckPorts>,
    scope: Option<&crate::scope::instrument::Taken>,
) -> String {
    let no_pads = CheckPorts::default();
    let pads = pads.unwrap_or(&no_pads);
    let resets: Vec<(String, bool)> = inputs
        .iter()
        .filter(|(n, w)| *w == 1 && n != clk)
        .filter_map(|(n, _)| reset_polarity(n).map(|hi| (n.clone(), hi)))
        .collect();
    let mut tb = String::from("`timescale 1ns/1ps\nmodule __check_tb;\n");
    for (n, w) in inputs {
        if inverted_clock == Some(n.as_str()) {
            tb.push_str(&format!("  wire [0:0] {n} = ~{clk};\n"));
            continue;
        }
        let init = resets
            .iter()
            .find(|(r, _)| r == n)
            .map(|(_, hi)| if *hi { "1'b1" } else { "1'b0" })
            .unwrap_or("0");
        tb.push_str(&format!("  reg [{}:0] {} = {};\n", w.saturating_sub(1), n, init));
    }
    for (n, w) in outputs {
        tb.push_str(&format!("  wire [{0}:0] __rtl_{1}, __gate_{1};\n", w.saturating_sub(1), n));
    }
    // In a debug image the analyzer replaces some user ports. Both serial lines stay idle.
    let mut extra: [Vec<String>; 2] = Default::default();
    if let Some(taken) = scope {
        extra[0].extend(taken.inputs.iter().map(|n| format!("    .{n}(1'b1)")));
        extra[0].extend(taken.outputs.iter().map(|n| format!("    .{n}()")));
        extra[1] = vec!["    .ff_scope_rx(1'b1)".into(), "    .ff_scope_tx()".into()];
    }
    let conns = |prefix: &str| -> String {
        inputs
            .iter()
            .map(|(n, _)| format!("    .{0}({0})", n))
            .chain(outputs.iter().map(|(n, _)| format!("    .{0}(__{1}_{0})", n, prefix)))
            .chain(extra[usize::from(prefix == "gate")].iter().cloned())
            .collect::<Vec<_>>()
            .join(",\n")
    };
    tb.push_str(&format!("  {} u_rtl (\n{}\n  );\n", top, conns("rtl")));
    if let Some(gate_mod) = gate_mod {
        tb.push_str(&format!("  {} u_gate (\n{}\n  );\n", gate_mod, conns("gate")));
    }
    tb.push_str("  integer __cyc, __b, __errs, __unknown, __compared;\n  integer __seed = 1;\n");
    let strict = outputs.iter().any(|(n, w)| (0..*w).any(|i| pads.floating.compared(n, i)));
    if strict {
        let widest = outputs.iter().map(|(_, w)| *w).max().unwrap_or(1);
        tb.push_str(&format!("  integer __floating = 0;\n  reg [{}:0] __undriven;\n", widest.max(1) - 1));
    }
    tb.push_str(&cyclonev::pad::drivers(pads));
    if let Some(samples) = notify_samples {
        // Unknown counts only increase. Once 25% of the entire check is
        // unknown, even a fully known tail cannot avoid the second pass.
        let threshold = (u128::from(samples) * WEAK_CHECK_PERCENT).div_ceil(100);
        tb.push_str(&format!(
            "  initial begin\n    wait (__unknown >= {threshold} && __compared > 0 && __errs == 0);\n    $display(\"{CONFIG_NOTICE}\");\n    $fflush();\n  end\n"
        ));
    }
    tb.push_str("  initial begin\n    __errs = 0; __unknown = 0; __compared = 0;\n");
    tb.push_str(&format!("    for (__cyc = 0; __cyc < {}; __cyc = __cyc + 1) begin\n", cycles));
    for (r, hi) in &resets {
        tb.push_str(&format!(
            "      if (__cyc == {}) {} = {};\n",
            reset_cycles,
            r,
            if *hi { "1'b0" } else { "1'b1" }
        ));
    }
    for (n, w) in inputs {
        if n == clk || inverted_clock == Some(n.as_str()) || resets.iter().any(|(r, _)| r == n) {
            continue;
        }
        let words = w.div_ceil(32).max(1);
        let guard = if configuration_input(n) { "if (!$test$plusargs(\"FPGAFLOW_STABLE_CONFIG\")) " } else { "" };
        tb.push_str(&format!("      {guard}{} = {{{}}};\n", n, vec!["$random(__seed)"; words].join(", ")));
    }
    tb.push_str(&cyclonev::pad::stimulus(pads));
    if clk.is_empty() {
        tb.push_str("      #9;\n");
    } else {
        tb.push_str(&format!("      #5 {} = 1'b1;\n      #4;\n", clk));
    }
    if gate_mod.is_none() {
        // Same inputs and sample point. Send every row, including warmup,
        // so the routed model sees every rising edge in order.
        let stimulus = inputs.iter().map(|(n, _)| n.as_str()).collect::<Vec<_>>().join(", ");
        let rtl = outputs.iter().map(|(n, _)| format!("__rtl_{n}")).collect::<Vec<_>>().join(", ");
        tb.push_str(&format!(
            "      $display(\"FFTRACE %0d %b %b\", __cyc, {{{stimulus}}}, {{{rtl}}});\n      #1 {clk} = 1'b0;\n"
        ));
        tb.push_str("    end\n    $display(\"FFTRACE DONE\");\n    $finish;\n  end\nendmodule\n");
        return tb;
    }
    tb.push_str(&format!(
        "      if (__cyc >= {}) begin\n",
        reset_cycles + CHECK_WARMUP_CYCLES
    ));
    for (n, w) in outputs {
        // A 'z' in the RTL means that the pin must float, unless a net without any driver can cause it.
        let must_float: Vec<bool> = (0..*w).map(|i| pads.floating.compared(n, i)).collect();
        let some = must_float.contains(&true);
        let ignore_z = if !must_float.contains(&false) {
            String::new()
        } else if some {
            let mask: String = must_float.iter().rev().map(|f| if *f { '0' } else { '1' }).collect();
            tb.push_str(&format!("        __undriven = {w}'b{mask};\n"));
            format!(" || (__rtl_{n}[__b] === 1'bz && __undriven[__b])")
        } else {
            format!(" || __rtl_{n}[__b] === 1'bz")
        };
        let count = if some { format!("            if (__rtl_{n}[__b] === 1'bz) __floating = __floating + 1;\n") } else { String::new() };
        // Verilog == can be true only when both vectors are entirely known.
        // X, Z and differences all take the original per-bit diagnostic path.
        if *w > 1 {
            tb.push_str(&format!("        if (__rtl_{n} == __gate_{n}) __compared = __compared + {w};\n        else\n"));
        }
        tb.push_str(&format!(
            "        for (__b = 0; __b < {w}; __b = __b + 1) begin\n          if (__rtl_{n}[__b] === 1'bx{ignore_z}) __unknown = __unknown + 1;\n          else begin\n            __compared = __compared + 1;\n{count}            if (__rtl_{n}[__b] !== __gate_{n}[__b]) begin\n              __errs = __errs + 1;\n              if (__errs <= 5) $display(\"MISMATCH cycle %0d: {n}[%0d] RTL=%b post-route=%b\", __cyc, __b, __rtl_{n}[__b], __gate_{n}[__b]);\n            end\n          end\n        end\n",
        ));
    }
    tb.push_str("      end\n");
    if clk.is_empty() {
        tb.push_str("      #1;\n");
    } else {
        tb.push_str(&format!("      #1 {} = 1'b0;\n", clk));
    }
    let (label, value) = if strict { (" floating=%0d", ", __floating") } else { ("", "") };
    tb.push_str(&format!(
        "    end\n    $display(\"CHECK RESULT cycles={cycles} compared=%0d unknown=%0d mismatches=%0d{label}\", __compared, __unknown, __errs{value});\n    $finish;\n  end\nendmodule\n"
    ));
    tb
}

const CONFIG_NOTICE: &str = "FPGAFLOW CHECK: configuration replay needed";

struct CheckPlan {
    samples: u64,
    has_config: bool,
    overlap: bool,
}

impl CheckPlan {
    fn new(ports: &CheckPorts, clk: &str, reset_cycles: u32, sources: &[PathBuf]) -> Self {
        let enabled = CHECK_CYCLES - reset_cycles - CHECK_WARMUP_CYCLES;
        let samples = ports.outputs.iter().map(|(_, width)| *width as u64).sum::<u64>() * u64::from(enabled);
        let has_config = ports.inputs.iter().any(|(n, _)| n != clk && configuration_input(n));
        // Only overlap plain RTL. Keep the original serial behavior for
        // system tasks, included sources, macros and unreadable inputs.
        let overlap = has_config && !sources.is_empty()
            && std::thread::available_parallelism().is_ok_and(|n| n.get() >= 2)
            && sources.iter().all(|path| plain_check_source(path).unwrap_or(false));
        Self { samples, has_config, overlap }
    }

    fn classify(&self, run: &ProcOutcome) -> StepResult {
        classify_samples(&run.end, &run.output, CHECK_CYCLES, Some(self.samples))
    }
}

fn plain_check_source(path: &Path) -> std::io::Result<bool> {
    let mut reader = BufReader::new(fs::File::open(path)?);
    loop {
        let bytes = reader.fill_buf()?;
        if bytes.is_empty() {
            return Ok(true);
        }
        if bytes.contains(&b'$') || bytes.contains(&b'`') {
            return Ok(false);
        }
        let n = bytes.len();
        reader.consume(n);
    }
}

enum CheckProgram {
    Ready(CheckPlan, Option<Box<clocked::Model>>),
    Unavailable(StepResult),
}

fn compile_post_pnr_check<R: Fn()>(
    tc: &NativeToolchain,
    ctx: &Ctx<'_, R>,
    iv: &Path,
    out_dir: &Path,
    src_dir: &Path,
    hdl_v: &[PathBuf],
    top: &str,
    clk: &str,
    ports: &CheckPorts,
    post_json: &str,
    reset_cycles: u32,
    model: Option<Box<clocked::Model>>,
    scope: Option<&crate::scope::instrument::Taken>,
) -> Result<CheckProgram, Stop> {
    let not_run = |why: String| CheckProgram::Unavailable(StepResult {
        state: "not run",
        line: format!("Simulation: no verdict ({})", why),
        note: Some(format!("Simulation check not run: {}", why)),
    });
    let gate_mod = format!("__gate_{}", top);
    let gate_p = out_dir.join("gate_check.v");

    let CheckPorts { inputs, outputs, .. } = ports;
    if outputs.is_empty() {
        return Ok(not_run(format!("{} has no outputs to compare", top)));
    }
    if let Some((bad, _)) = inputs.iter().chain(outputs.iter()).find(|(n, _)| !valid_identifier(n)) {
        return Ok(not_run(format!("port name '{}' is not a plain identifier", bad)));
    }
    let clk = if inputs.iter().any(|(n, w)| n == clk && *w == 1) { clk } else { "" };
    let plan = CheckPlan::new(ports, clk, reset_cycles, hdl_v);
    let partner = differential_partner(post_json, clk);
    let testbench = |gate| check_tb_with_pads(
        top, gate, inputs, outputs, clk, CHECK_CYCLES,
        reset_cycles, plan.overlap.then_some(plan.samples), partner.as_deref(), Some(ports), scope,
    );
    // Preserve the four-state testbench for independent replay against
    // gate_check.v, including after an implementation-only restore. Keep
    // the exact stimulus program compiled for the native checker separately.
    let mut tb_p = out_dir.join("check_tb.v");
    if let Err(e) = fs::write(&tb_p, testbench(Some(&gate_mod))) {
        return Ok(not_run(format!("could not write the simulation testbench: {e}")));
    }
    if model.is_some() {
        tb_p = out_dir.join("check_trace.v");
        if let Err(e) = fs::write(&tb_p, testbench(None)) {
            return Ok(not_run(format!("could not write the simulation trace driver: {e}")));
        }
    }
    let exe = out_dir.join("check.vvp");

    let mut cc = tc.cmd(iv);
    cc.current_dir(out_dir)
        .args(["-g2012", "-DNO_INCLUDES", "-s", "__check_tb"])
        .arg(format!("-I{}", src_dir.display()))
        .arg(format!("-I{}", out_dir.join("fw").display()))
        .arg("-o")
        .arg(&exe);
    if post_json.contains(r#""type":"CC_PLL""#) {
        cc.arg(out_dir.join("gatemate_pll.v"));
    }
    if post_json.contains("SB_MAC16") {
        if let Err(e) = primitives::attach_mac(&mut cc, tc, out_dir) {
            return Ok(not_run(format!("could not load the iCE40 model: {e}")));
        }
    }
    if let Err(e) = primitives::attach(&mut cc, out_dir, post_json) {
        return Ok(not_run(format!("could not load primitive models: {}", e)));
    }
    for f in hdl_v {
        cc.arg(f);
    }
    if model.is_none() {
        cc.arg(&gate_p);
    }
    cc.arg(&tb_p);
    let co = ctx.run(cc, Some(Duration::from_secs(600)))?;
    let _ = fs::write(out_dir.join("check_compile.log"), &co.output);
    if !co.success() {
        let first = co.output.lines().find(|l| !l.trim().is_empty()).unwrap_or("").trim().to_string();
        return Ok(not_run(format!("the check testbench does not compile: {}", first)));
    }
    Ok(CheckProgram::Ready(plan, model))
}

// Both comparisons share the timeout. If the first one used the entire
// budget, the second has no verdict and the build cannot be verified.
fn stable_check_budget(limit: Duration, elapsed: Duration) -> Result<Duration, StepResult> {
    let remaining = limit.saturating_sub(elapsed);
    if remaining.is_zero() {
        let mut result = classify_check(&ProcEnd::TimedOut, "", CHECK_CYCLES);
        result.line.push_str(" before checking with configuration inputs held at zero");
        Err(result)
    } else {
        Ok(remaining)
    }
}

fn run_compiled_check<R: Fn()>(
    tc: &NativeToolchain,
    ctx: &Ctx<'_, R>,
    vvp: &Path,
    out_dir: &Path,
    program: CheckProgram,
    reset_cycles: u32,
) -> Result<StepResult, Stop> {
    match program {
        CheckProgram::Unavailable(result) => Ok(result),
        CheckProgram::Ready(plan, model) => {
            ctx.log(format!("Simulation check: RTL against the post-route netlist, {CHECK_CYCLES} cycles, {reset_cycles} reset cycles…"));
            if let Some(mut model) = model {
                ctx.log("Simulation uses Icarus RTL and native evaluation of synchronous post-route gates.");
                let limit = env_secs("FPGAFLOW_CHECK_TIMEOUT", 3600);
                let start = Instant::now();
                let mut cmd = tc.standalone_cmd(vvp);
                cmd.current_dir(out_dir).arg("-n").arg(out_dir.join("check.vvp"));
                let mut run = ctx.run(cmd, Some(limit))?;
                if run.success() {
                    let report = model.compare(&run.output, || ctx.cancelled() || start.elapsed() >= limit);
                    if ctx.cancelled() { return Err(Stop::Cancelled); }
                    run.output = report.unwrap_or_else(|| "Incomplete or invalid RTL sample trace".into());
                    if start.elapsed() >= limit {
                        run.end = ProcEnd::TimedOut;
                    }
                } else {
                    // Never interpret user output as a successful native comparison.
                    run.output = format!("RTL sample trace failed ({:?})", run.end);
                }
                let _ = fs::write(out_dir.join("check.log"), &run.output);
                return Ok(plan.classify(&run));
            }
            run_post_pnr_check(tc, ctx, vvp, out_dir, plan)
        }
    }
}

fn run_post_pnr_check<R: Fn()>(
    tc: &NativeToolchain,
    ctx: &Ctx<'_, R>,
    vvp: &Path,
    out_dir: &Path,
    plan: CheckPlan,
) -> Result<StepResult, Stop> {
    let exe = out_dir.join("check.vvp");
    let command = || {
        let mut cmd = tc.standalone_cmd(vvp);
        cmd.current_dir(out_dir).arg("-n").arg(&exe);
        cmd
    };
    let limit = env_secs("FPGAFLOW_CHECK_TIMEOUT", 3600);
    let start = Instant::now();
    let cancel = ctx.cancel;
    let discard = AtomicBool::new(false);
    let replay = || {
        let remaining = stable_check_budget(limit, start.elapsed())?;
        let mut extra = command();
        extra.arg("+FPGAFLOW_STABLE_CONFIG");
        let stopped = || cancel.load(Ordering::Relaxed) || discard.load(Ordering::Relaxed);
        Ok(run_proc_inner(extra, ToolIo::Log, &stopped, Some(remaining), &mut |_| {}))
    };
    std::thread::scope(|scope| {
        let mut pending = None;
        let primary = run_proc(command(), Some(cancel), Some(limit), &mut |line| {
            if plan.overlap && line == CONFIG_NOTICE && pending.is_none() {
                pending = std::thread::Builder::new().spawn_scoped(scope, replay).ok();
            }
        });
        if primary.end == ProcEnd::Cancelled || ctx.cancelled() {
            discard.store(true, Ordering::Relaxed);
            return Err(Stop::Cancelled);
        }
        let _ = fs::write(out_dir.join("check.log"), &primary.output);
        let mut result = plan.classify(&primary);
        // The final comparison is authoritative even after an early notice.
        if result.state != "pass" || result.note.is_none() || !plan.has_config {
            discard.store(true, Ordering::Relaxed);
            return Ok(result);
        }
        ctx.log("  Many unknown outputs in RTL. Also checking with configuration inputs held at zero…");
        let second = match pending {
            Some(worker) => worker.join().map_err(|_| Stop::Refused("Configuration check worker failed".into()))?,
            None => replay(),
        };
        let run = match second {
            Ok(run) => run,
            Err(incomplete) => return Ok(incomplete),
        };
        if run.end == ProcEnd::Cancelled || ctx.cancelled() {
            return Err(Stop::Cancelled);
        }
        let _ = fs::write(out_dir.join("check_stable.log"), &run.output);
        let mut stable = plan.classify(&run);
        if stable.state != "pass" {
            stable.line.push_str(" (configuration inputs held at zero)");
            return Ok(stable);
        }
        result.line.push_str(&format!(". With configuration held at zero, {}", stable.line.trim_start_matches("Simulation: ")));
        Ok(result)
    })
}

// Every placement worker reads this file. Keep the complete design and
// all instantiated black boxes, including calls from nested modules. %M
// maps each cell to its implementing module. Exclude the top explicitly.
// Running hierarchy again here can re-elaborate parameterized primitives.
const WRITE_SYNTH_NETLIST: &str =
    "delete =A:blackbox=1 =A:top %d =c:* %M %d; write_json synth.json";

type PortList = Vec<(String, usize)>;

#[derive(Clone, Default, PartialEq, Eq)]
struct CheckPorts {
    inputs: PortList,
    outputs: PortList,
    inouts: Vec<String>,
    floating: tristate::Floating,
}

struct SynthInterface {
    top: String,
    ports: PortList,
    resources: routing::Resources,
    check_ports: CheckPorts,
}

fn synth_interface(netlist: Option<&Value>, prefer_top: &str, flow: &str, device: &str) -> SynthInterface {
    let Some(mods) = netlist.and_then(|v| v.get("modules")).and_then(Value::as_object) else {
        return SynthInterface {
            top: prefer_top.to_string(),
            ports: Vec::new(),
            resources: routing::Resources::Logic,
            check_ports: CheckPorts::default(),
        };
    };
    let top = if !prefer_top.is_empty() && mods.contains_key(prefer_top) {
        prefer_top.to_string()
    } else {
        mods.iter()
            .find(|(_, m)| {
                m.get("attributes")
                    .and_then(|a| a.get("top"))
                    .and_then(|t| t.as_str().map(|s| s.ends_with('1')).or_else(|| t.as_u64().map(|n| n != 0)))
                    .unwrap_or(false)
            })
            .or_else(|| mods.iter().next())
            .map(|(k, _)| k.clone())
            .unwrap_or_else(|| prefer_top.to_string())
    };
    let mut ports = Vec::new();
    let mut check_ports = CheckPorts::default();
    if let Some(pobj) = mods.get(&top).and_then(|m| m.get("ports")).and_then(Value::as_object) {
        for (name, pv) in pobj {
            let width = pv.get("bits").and_then(Value::as_array).map(Vec::len).unwrap_or(1);
            ports.push((name.clone(), width));
            match pv.get("direction").and_then(Value::as_str).unwrap_or("input") {
                "output" => check_ports.outputs.push((name.clone(), width)),
                "input" => check_ports.inputs.push((name.clone(), width)),
                _ => check_ports.inouts.push(name.clone()),
            }
        }
    }
    ports.sort_by(|a, b| a.0.cmp(&b.0));
    check_ports.inputs.sort_by(|a, b| a.0.cmp(&b.0));
    check_ports.outputs.sort_by(|a, b| a.0.cmp(&b.0));
    check_ports.inouts.sort();
    let resources = mods.get(&top)
        .map(|module| routing::Resources::detect(flow, device, &module["cells"]))
        .unwrap_or(routing::Resources::Logic);
    SynthInterface { top, ports, resources, check_ports }
}

/// Per-clock figures of a nextpnr log: the last report of each clock wins (post-route follows
/// the placement estimate). `<async>` paths are not clocks.
pub fn parse_pnr_clocks(log: &str) -> Vec<(String, f64)> {
    let mut order: Vec<String> = Vec::new();
    let mut val: HashMap<String, f64> = HashMap::new();
    for line in log.lines() {
        let Some(pos) = line.find("Max frequency for clock") else { continue };
        let rest = &line[pos + "Max frequency for clock".len()..];
        let Some(q1) = rest.find('\'') else { continue };
        let Some(q2) = rest[q1 + 1..].find("':") else { continue };
        let name = &rest[q1 + 1..q1 + 1 + q2];
        if name.contains("<async>") {
            continue;
        }
        let after = rest[q1 + 1 + q2 + 2..].trim_start();
        let Some(v) = after.split_whitespace().next().and_then(|n| n.parse::<f64>().ok()) else { continue };
        if !val.contains_key(name) {
            order.push(name.to_string());
        }
        val.insert(name.to_string(), v);
    }
    order.into_iter().map(|n| { let v = val[&n]; (n, v) }).collect()
}

/// The design's fmax from a nextpnr log: the slowest clock of the final report.
pub fn parse_pnr_fmax(log: &str) -> Option<f64> {
    parse_pnr_clocks(log)
        .into_iter()
        .map(|(_, v)| v)
        .fold(None, |acc: Option<f64>, v| Some(acc.map_or(v, |a| a.min(v))))
}

fn time_ice40(
    tc: &NativeToolchain,
    exe: &Path,
    dev: &DeviceRow,
    asc: &Path,
    cancel: &AtomicBool,
) -> Option<(f64, String)> {
    let chipdb = tc.icebox_dir().join(format!("chipdb-{}.txt", dev.die_name()));
    let mut cmd = tc.standalone_cmd(exe);
    cmd.current_dir(asc.parent()?).args(["-d", dev.nextpnr_name(), "-m", "-t", "-i"]);
    if chipdb.is_file() {
        cmd.arg("-C").arg(&chipdb);
    }
    cmd.arg(asc);
    let result = run_quiet(cmd, Some(cancel), Some(Duration::from_secs(600)));
    if !result.success() {
        return None;
    }
    let mhz = parse_icetime_mhz(&result.output).filter(|f| f.is_finite() && *f > 0.0)?;
    Some((mhz, result.output))
}

fn parse_icetime_mhz(txt: &str) -> Option<f64> {
    for line in txt.lines() {
        if let Some(p) = line.find(" MHz)") {
            if let Some(lp) = line[..p].rfind('(') {
                if let Ok(v) = line[lp + 1..p].trim().parse::<f64>() {
                    return Some(v);
                }
            }
        }
    }
    None
}

impl DeviceRow {
    pub fn die_name(&self) -> &str {
        if !self.die.is_empty() && self.die != "-" {
            &self.die
        } else {
            &self.device
        }
    }
    pub fn nextpnr_name(&self) -> &str {
        if !self.nextpnr.is_empty() && self.nextpnr != "-" {
            &self.nextpnr
        } else {
            &self.device
        }
    }
    pub fn yfam_name(&self) -> &str {
        &self.yfam
    }
}

/// Parameter-complete behavioural models for the post-route netlist (nextpnr trailing-space
/// parameters, SD/SEL, L6MUX21 FXA/FXB, unconnected pull-ups/pull-downs).
const IO_STUBS_V: &str = include_str!("engine/io_stubs.v");


#[cfg(test)]
mod tests {
    use super::*;

    fn list_tests() -> Command {
        let mut cmd = Command::new(std::env::current_exe().unwrap());
        cmd.arg("--list");
        #[cfg(windows)]
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd
    }

    #[test]
    fn binary_capture_keeps_exact_limit_and_streams_larger_results() {
        let dir = create_run_dir(&std::env::temp_dir(), "capture_test").unwrap();
        let expected = list_tests().output().unwrap().stdout;
        assert!(!expected.is_empty());
        for limit in [expected.len(), expected.len() - 1, 3, 0] {
            let (data, rx) = mpsc::channel();
            let result = run_proc_inner(
                list_tests(),
                ToolIo::Capture { limit, spill_dir: dir.clone(), data },
                &|| false,
                Some(Duration::from_secs(10)),
                &mut |_| {},
            );
            assert!(result.success(), "{result:?}");
            assert!(result.output.is_empty());
            match rx.try_recv().unwrap() {
                Captured::Bytes(bytes) => {
                    assert_eq!(limit, expected.len());
                    assert_eq!(bytes, expected);
                }
                Captured::File(file) => {
                    assert!(limit < expected.len());
                    assert!(file.0.starts_with(&dir));
                    assert_eq!(fs::read(&file.0).unwrap(), expected);
                }
            }
            assert!(fs::read_dir(&dir).unwrap().next().is_none());
        }
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn binary_capture_never_accepts_a_partial_transfer() {
        use std::io::Read;
        struct Broken;
        impl Read for Broken {
            fn read(&mut self, _: &mut [u8]) -> std::io::Result<usize> {
                Err(std::io::Error::other("broken producer"))
            }
        }
        let dir = create_run_dir(&std::env::temp_dir(), "capture_failure").unwrap();
        let bytes = [42u8; 65536];
        for limit in [16, bytes.len(), bytes.len() + 1] {
            let stream = bytes.as_slice().chain(Broken);
            assert!(capture_output(stream, limit, &dir).is_err());
            assert!(fs::read_dir(&dir).unwrap().next().is_none());
        }
        assert!(capture_output(bytes.as_slice(), 1, &dir.join("missing")).is_err());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn unread_input_is_not_acknowledged_even_when_child_succeeds() {
        // Listing the tests exits successfully without consuming stdin.
        let (sent, rx) = mpsc::channel();
        let bytes = Arc::new(vec![b'x'; 4 * 1024 * 1024]);
        let result = run_proc_inner(
            list_tests(),
            ToolIo::Feed { bytes, sent },
            &|| false,
            Some(Duration::from_secs(10)),
            &mut |_| {},
        );
        assert!(result.success(), "{result:?}");
        assert!(result.output.contains("unread_input_is_not_acknowledged"));
        assert!(rx.try_recv().is_err());
    }

    const BEST_LOG: &str = include_str!("../testdata/ice40_hx1k_best.log");
    const FAIL_LOG: &str = include_str!("../testdata/ice40_hx1k_timing_fail.log");
    const CRC8_V: &str = include_str!("../../designs/crc8_hx1k/crc8.v");
    const ACC8_V: &str = include_str!("../../designs/acc8_ecp5/acc8.v");

    fn table() -> Vec<DeviceRow> {
        crate::core::parse_device_table(include_str!("../../lib/devices.tsv")).expect("device table parses")
    }

    fn dev<'a>(rows: &'a [DeviceRow], name: &str) -> &'a DeviceRow {
        rows.iter().find(|d| d.device == name).expect("device row")
    }

    #[test]
    fn fmax_is_final_report_of_slowest_clock() {
        // timing met: the placement estimate 197.08 is superseded by the post-route 211.33
        assert_eq!(parse_pnr_fmax(BEST_LOG), Some(211.33));
        // 900 MHz target missed: the ERROR line still carries the real post-route figure
        assert_eq!(parse_pnr_fmax(FAIL_LOG), Some(190.99));
    }

    #[test]
    fn fmax_takes_minimum_over_clocks_and_ignores_async() {
        let log = "Info: Max frequency for clock 'fast': 300.00 MHz (PASS at 100.00 MHz)\n\
                   Info: Max frequency for clock 'slow': 120.50 MHz (PASS at 100.00 MHz)\n\
                   Info: Max frequency for clock '<async>': 10.00 MHz\n\
                   Info: Max delay <async> -> posedge fast: 3.0 ns\n";
        assert_eq!(parse_pnr_fmax(log), Some(120.5));
        assert_eq!(parse_pnr_clocks(log).len(), 2);
        assert_eq!(parse_pnr_fmax("Info: Program finished normally.\n"), None);
    }

    #[test]
    fn gowin_reports_final_lut_counts_when_reopened() {
        let report = br#"{"utilization":{"DUMMY_CELL":{"available":0,"used":32},"SPINE_SELECT":{"available":0,"used":1},"GND":{"available":1,"used":1},"ALU":{"available":6480,"used":384},"DFF":{"available":6480,"used":287},"LUT4":{"available":8640,"used":696}}}"#;
        let dir = new_run_dir("gowin_report").unwrap();
        fs::write(dir.join("route.report.json"), report).unwrap();
        fs::write(dir.join("flow.json"), r#"{"device":"GW1N-9C","part":"GW1N-LV9LQ144C6/I5","build":"ok","utilization":[{"name":"LUT4","used":1001,"total":8640,"pct":11}]}"#).unwrap();
        let rep = crate::core::collect_report(&dir, None, &dir);
        let _ = fs::remove_dir_all(dir);
        let got: Vec<_> = rep.utilization.iter().map(|item| (item.name.as_str(), item.used, item.pct)).collect();
        assert_eq!(got.len(), 4);
        assert_eq!(&got[..3], &[("LUT4",696,8),("DFF",287,4),("ALU",384,5)]);
        assert!(crate::core::gowin_utilization(br#"{"utilization":{}}"#).is_err());
        assert!(crate::core::gowin_utilization(br#"{"utilization":{"LUT4":{"available":0,"used":1}}}"#).is_err());
    }

    #[test]
    fn utilization_from_fixture() {
        let u = crate::core::parse_utilization_text(BEST_LOG);
        let lc = u.iter().find(|x| x.name == "ICESTORM_LC").expect("ICESTORM_LC row");
        assert_eq!((lc.used, lc.total, lc.pct), (730, 1280, 57));
        let io = u.iter().find(|x| x.name == "SB_IO").expect("SB_IO row");
        assert_eq!((io.used, io.total, io.pct), (29, 96, 30));
        let gb = u.iter().find(|x| x.name == "SB_GB").expect("SB_GB row");
        assert_eq!((gb.used, gb.total), (2, 8));
        assert!(u.iter().all(|x| x.name != "ICESTORM_RAM"), "unused rows are dropped");
    }

    #[test]
    fn utilization_keeps_only_last_block() {
        let log = "Info: Device utilisation:\nInfo: \t  TRELLIS_COMB:  10/  100  10%\n\nInfo: Device utilisation:\nInfo: \t  TRELLIS_COMB:  20/  100  20%\nInfo: \t  TRELLIS_IO:   0/  50  0%\n\nInfo: done\n";
        let u = crate::core::parse_utilization_text(log);
        assert_eq!(u.len(), 1);
        assert_eq!(u[0].used, 20);
    }

    #[test]
    fn formal_classification() {
        let pass = classify_formal(&ProcEnd::Exited(0), "", 10);
        assert_eq!(pass.state, "pass");
        assert!(pass.line.contains("post-route netlist"));
        let fail = classify_formal(
            &ProcEnd::Exited(1),
            "ERROR: Found 3 unproven $equiv cells in 'equiv_status -assert'.\n",
            10,
        );
        assert_eq!(fail.state, "unproven");
        assert!(fail.line.contains("3 equivalence cells could not be proven"), "{}", fail.line);
        assert!(fail.note.as_deref().unwrap().contains("inconclusive"));
        assert!(!pass.line.contains('\u{2261}'));
        let tool = classify_formal(&ProcEnd::Exited(1), "ERROR: Can't open input file `post_pnr.json' for reading\n", 10);
        assert_eq!(tool.state, "not run");
        assert!(tool.note.unwrap().contains("could not run"));
        let memory = classify_formal(&ProcEnd::Exited(1), "ERROR: Gold module contains memories or processes.", 10);
        assert_eq!(memory.state, "not run");
        assert!(memory.line.contains("unverified"));
        assert!(memory.note.unwrap().contains("formal.log"));
        let zero = classify_formal(&ProcEnd::Exited(1), "Found 0 unproven $equiv cells\nERROR: something else\n", 10);
        assert_eq!(zero.state, "not run");
        assert_eq!(classify_formal(&ProcEnd::TimedOut, "", 60).state, "not run");
        assert_eq!(classify_formal(&ProcEnd::SpawnFailed("x".into()), "", 60).state, "not run");
        let late = classify_formal(&ProcEnd::TimedOut, "", 120);
        assert_eq!((late.state, late.line.as_str()), ("not run", "Formal: timed out after 120 s"));
        assert!(late.note.unwrap().contains("Close other programs and build again"));
    }

    /// Only the proof over all states can decide a design with memories.
    #[test]
    fn designs_with_memories_get_more_time_for_the_proof() {
        let hour = Duration::from_secs(3600);
        let cell = |ty: &str| format!(r#"{{"cells":{{"a":{{"type":"{ty}"}}}}}}"#);
        for ty in ["ICESTORM_RAM", "DP16KD", "TRELLIS_RAMW", "DP8KC", "NX_EBR", "FPGAFLOW_GW_SP9", "FPGAFLOW_X7_BRAM", "MISTRAL_M10K", "CC_BRAM_20K"] {
            assert_eq!(transition_limit(hour, &cell(ty)).as_secs(), 120, "{ty}");
        }
        for ty in ["ICESTORM_LC", "SB_MAC16", "MULT18X18D", "CC_PLL"] {
            assert_eq!(transition_limit(hour, &cell(ty)).as_secs(), 30, "{ty}");
        }
        assert_eq!(transition_limit(Duration::from_secs(14), &cell("ICESTORM_RAM")).as_secs(), 14);
    }

    #[test]
    fn a_trial_build_takes_no_pins_from_the_file_of_another_family() {
        let dir = new_run_dir("foreign-pins").unwrap();
        let file = |ext: &str, text: &str| {
            let path = dir.join(format!("pins.{ext}"));
            fs::write(&path, text).unwrap();
            (ext.to_string(), path)
        };
        let pcf = file("pcf", "set_io clk 21\nset_io led 95\nset_frequency clk 12\n");
        let lpf = file("lpf", "LOCATE COMP \"led\" SITE \"A13\";\nIOBUF PORT \"led\" IO_TYPE=LVCMOS33;\n");
        let files = [pcf, lpf];

        let trial = read_constraints(&files, "lpf", false, true, "ECP5").unwrap();
        assert_eq!(trial.merged.pins, BTreeMap::from([("led".to_string(), "A13".to_string())]));
        assert_eq!(trial.merged.clocks.get("clk"), Some(&12.0));
        assert_eq!(trial.ignored, ["pins.pcf"]);
        assert!(trial.native.contains("LOCATE") && !trial.native.contains("set_io"));

        // Without automatic pins the build uses what the project says.
        let normal = read_constraints(&files, "lpf", false, false, "ECP5").unwrap();
        assert_eq!(normal.merged.pins.get("clk").map(String::as_str), Some("21"));
        assert!(normal.ignored.is_empty());

        // These families refuse a foreign file, except in a trial build.
        assert!(read_constraints(&files, "xdc", true, false, "Artix-7").is_err());
        let exact = read_constraints(&files, "xdc", true, true, "Artix-7").unwrap();
        assert!(exact.merged.pins.is_empty());
        assert_eq!(exact.ignored, ["pins.pcf", "pins.lpf"]);
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_trial_build_drops_pins_that_the_package_does_not_have() {
        let mut pins: BTreeMap<String, String> =
            [("clk", "35"), ("led", "D10"), ("tx", "b2")].map(|(a, b)| (a.to_string(), b.to_string())).into();
        let known = ["35", "B2"].map(String::from);
        assert_eq!(drop_missing_pins(&mut pins, &known), ["led D10"]);
        assert_eq!(pins.keys().collect::<Vec<_>>(), ["clk", "tx"]);
    }

    /// The registers have an asynchronous reset, as in the models of GateMate.
    #[test]
    #[ignore = "requires bundled Yosys"]
    fn bounded_search_finds_every_difference_and_accepts_undefined_levels() {
        let tc = NativeToolchain::detect(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()).unwrap();
        let dir = new_run_dir("bmc").unwrap();
        let good = "q <= {q[0], d}";
        for body in [good, "q <= {q[0], ~d}", "q <= {q[0], 1'b1}", "q <= {q[0], 1'b0}", "q <= {q[1], d}"] {
            for start in ["1'bx", "1'b0"] {
                // The undefined output of the first netlist allows any level in the second.
                let module = |name: &str, body: &str, x: &str| format!(
                    "module {name}(input clk, r, d, output reg [1:0] q, output u); initial q = 0; assign u = {x};
                     always @(posedge clk or posedge r) if (r) q <= 0; else {body}; endmodule\n");
                fs::write(dir.join("t.v"), module("gold", good, start) + &module("gate", body, "1'b1")).unwrap();
                for (levels, differs) in [(BmcLevels::All, true), (BmcLevels::Defined, body != good || start == "1'b0")] {
                    let mut cmd = tc.standalone_cmd(tc.synth.as_ref().unwrap());
                    cmd.current_dir(&dir).args(["-p", &format!("read_verilog t.v; proc; opt_clean; {}", bmc_script(levels, 6, 20))]);
                    let run = run_quiet(cmd, None, Some(Duration::from_secs(30)));
                    assert_eq!(classify_bmc(&run.end, &run.output), Some(differs), "{body} {start}: {}", run.output);
                }
            }
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn bmc_classification() {
        assert_eq!(
            classify_bmc(&ProcEnd::Exited(1), "SAT proof finished - model found: FAIL!\nERROR: Called with -verify and proof did fail!\n"),
            Some(true)
        );
        assert_eq!(classify_bmc(&ProcEnd::Exited(0), "SAT proof finished - no model found: SUCCESS!\n"), Some(false));
        assert_eq!(classify_bmc(&ProcEnd::TimedOut, ""), None);
        assert_eq!(classify_bmc(&ProcEnd::Exited(1), "ERROR: Module `gate' not found\n"), None);
        let timeout = "the bounded counterexample search gave no verdict within 9 s";
        assert_eq!(bmc_problem(&ProcEnd::TimedOut, "", 9), timeout);
        let log = "Interrupted SAT solver: TIMEOUT!\nERROR: Called with -verify and proof did time out!\n";
        assert_eq!(classify_bmc(&ProcEnd::Exited(1), log), None);
        assert_eq!(bmc_problem(&ProcEnd::Exited(1), log, 9), timeout);
        assert_eq!(bmc_problem(&ProcEnd::Exited(1), "ERROR: Module `gate' not found.\n", 9),
            "the bounded counterexample search stopped without a verdict: ERROR: Module `gate' not found. See formal_bmc.log");
    }

    #[test]
    fn check_plan_counts_only_observed_bits_and_excludes_external_effects() {
        let dir = new_run_dir("sample_plan").unwrap();
        let source = dir.join("example.v");
        let ports = CheckPorts {
            inputs: vec![("clk".into(), 1), ("mode".into(), 2)],
            outputs: vec![("led".into(), 4), ("data".into(), 5)],
            inouts: vec!["pad".into()],
            ..Default::default()
        };
        let plan = || CheckPlan::new(&ports, "clk", 40, std::slice::from_ref(&source));
        assert!(!plan().overlap);
        fs::write(&source, "module sample; endmodule").unwrap();
        let clean = plan();
        assert!(clean.has_config);
        assert_eq!(clean.samples, (2000 - 40 - 16) * 9);
        assert_eq!(clean.overlap, std::thread::available_parallelism().is_ok_and(|n| n.get() >= 2));
        fs::write(&source, format!("{}$finish;", " ".repeat(32768))).unwrap();
        assert!(!plan().overlap);
        for text in ["initial $readmemh(\"mem.hex\", mem);", "`include \"user.vh\"", "`WRITER(handle)"] {
            fs::write(&source, text).unwrap();
            assert!(!plan().overlap);
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn check_rejects_missing_extra_and_overflowing_samples() {
        let classify = |cmp: u64, unknown: u64, errors: usize| {
            let line = format!("CHECK RESULT cycles=2000 compared={cmp} unknown={unknown} mismatches={errors}");
            classify_samples(&ProcEnd::Exited(0), &line, 2000, Some(15792))
        };
        assert_eq!(classify(6676, 9116, 0).state, "pass");
        for (compared, unknown) in [(15791, 0), (6676, 9117), (u64::MAX, 15793)] {
            let incomplete = classify(compared, unknown, 0);
            assert_eq!(incomplete.state, "not run");
            assert!(incomplete.line.contains("expected 15792 output samples"));
        }
        assert_eq!(classify(8, 0, 1).state, "fail");
    }

    #[test]
    fn check_reports_floating_outputs_on_both_sides() {
        let classify = |text: &str| classify_samples(&ProcEnd::Exited(0), text, 2000, Some(1000));
        let same = classify("CHECK RESULT cycles=2000 compared=900 unknown=100 mismatches=0 floating=240\n");
        assert_eq!(same.state, "pass");
        assert_eq!(
            same.line,
            "Simulation: post-route netlist matches RTL, 2000 cycles, 0 mismatches, 24% of output samples floating in both \
             (10% of output samples unknown in RTL, not compared)"
        );
        let never = classify("CHECK RESULT cycles=2000 compared=1000 unknown=0 mismatches=0 floating=0\n");
        assert_eq!(never.line, "Simulation: post-route netlist matches RTL, 2000 cycles, 0 mismatches");
        let drives = classify(
            "MISMATCH cycle 30: y RTL=z post-route=0\nCHECK RESULT cycles=2000 compared=1000 unknown=0 mismatches=9 floating=0\n",
        );
        assert_eq!(drives.state, "fail");
        assert!(drives.note.unwrap().ends_with("The pin drives where the source lets it float"));
        let level = classify(
            "MISMATCH cycle 30: y RTL=1 post-route=z\nCHECK RESULT cycles=2000 compared=1000 unknown=0 mismatches=9 floating=0\n",
        );
        assert_eq!(level.state, "fail");
        assert!(!level.note.unwrap().contains("float"));
    }

    #[test]
    fn supplemental_simulation_requires_time_for_a_verdict() {
        let limit = Duration::from_secs(2);
        assert_eq!(stable_check_budget(limit, Duration::from_secs(1)).ok(), Some(Duration::from_secs(1)));
        for elapsed in [limit, limit + Duration::from_millis(1)] {
            let missing = stable_check_budget(limit, elapsed).err().unwrap();
            assert_eq!(missing.state, "not run");
            assert!(missing.line.contains("timed out"));
            assert!(missing.line.contains("configuration"));
        }
    }

    #[test]
    fn check_classification() {
        let ok = classify_check(&ProcEnd::Exited(0), "CHECK RESULT cycles=2000 compared=500 unknown=0 mismatches=0\n", 2000);
        assert_eq!(ok.state, "pass");
        assert_eq!(ok.line, "Simulation: post-route netlist matches RTL, 2000 cycles, 0 mismatches");
        let bad = classify_check(
            &ProcEnd::Exited(0),
            "MISMATCH cycle 30: q[0] RTL=1 post-route=0\nCHECK RESULT cycles=2000 compared=500 unknown=0 mismatches=4\n",
            2000,
        );
        assert_eq!(bad.state, "fail");
        let all_x = classify_check(&ProcEnd::Exited(0), "CHECK RESULT cycles=2000 compared=0 unknown=900 mismatches=0\n", 2000);
        assert_eq!(all_x.state, "not run");
        let weak = classify_check(&ProcEnd::Exited(0), "CHECK RESULT cycles=2000 compared=10 unknown=90 mismatches=0\n", 2000);
        assert_eq!(weak.state, "pass");
        assert!(weak.note.is_some());
        assert_eq!(classify_check(&ProcEnd::Exited(1), "garbage\n", 2000).state, "not run");
        let summary = "CHECK RESULT cycles=2000 compared=500 unknown=0 mismatches=0";
        for (code, line) in [
            (1, summary.to_owned()),
            (0, summary.replace("2000", "1")),
            (0, summary.replace("mismatches=0", "mismatches=?")),
            (0, format!("{summary}\n{summary}")),
        ] {
            assert_eq!(classify_check(&ProcEnd::Exited(code), &line, 2000).state, "not run");
        }
    }

    #[test]
    fn verdict_rules() {
        let mut r = BuildReport {
            build_ok: true,
            timing_state: "met".into(),
            check_state: "pass".into(),
            formal_state: "pass".into(),
            ..Default::default()
        };
        assert_eq!(r.verdict(), Verdict::Verified);
        assert_eq!(r.exit_code(), 0);
        r.timing_state = "no clock".into();
        assert_eq!(r.verdict(), Verdict::Verified);
        r.formal_state = "not run".into();
        assert_eq!(r.verdict(), Verdict::Unverified);
        assert_eq!(r.exit_code(), 3);
        assert_eq!(r.verdict().label(), "Not fully verified");
        r.formal_state = "unproven".into();
        assert_eq!(r.verdict(), Verdict::Unverified);
        assert_eq!(r.exit_code(), 3);
        assert_eq!(r.verdict_reasons(), vec!["formal check inconclusive".to_string()]);
        r.timing_state = "missed".into();
        assert_eq!(r.verdict(), Verdict::Failed);
        assert_eq!(r.exit_code(), 1);
        r.timing_state = "met".into();
        r.check_state = "fail".into();
        assert_eq!(r.exit_code(), 1);
        r.check_state = "pass".into();
        r.formal_state = "pass".into();
        r.timing_state = "hold violation".into();
        assert_eq!(r.verdict(), Verdict::Failed);
        assert_eq!(r.exit_code(), 1);
        assert!(r.verdict_reasons()[0].contains("hold time"));
        r.timing_state = "not run".into();
        assert_eq!(r.verdict(), Verdict::Unverified);
        r.build_ok = false;
        assert_eq!(r.verdict(), Verdict::Failed);
        assert_eq!(r.exit_code(), 4);
        assert_eq!(Verdict::Verified.label(), "Verified");
        assert_eq!(Verdict::Failed.label(), "Failed");
    }

    fn port<'a>(m: &'a HdlModule, n: &str) -> &'a HdlPort {
        m.ports.iter().find(|p| p.name == n).unwrap_or_else(|| panic!("port {} in {:?}", n, m.ports))
    }

    #[test]
    fn header_parser_one_line_ansi() {
        let mods = parse_verilog_modules(CRC8_V);
        assert_eq!(mods.len(), 1);
        let m = &mods[0];
        assert_eq!(m.name, "crc8");
        let names: Vec<&str> = m.ports.iter().map(|p| p.name.as_str()).collect();
        assert_eq!(names, ["clk", "rst", "din", "sel", "dout", "par"]);
        assert_eq!(port(m, "din").width, 8);
        assert_eq!(port(m, "sel").width, 3);
        assert_eq!(port(m, "dout").dir, PortDir::Output);
        assert_eq!(port(m, "par").width, 8);
        assert!(m.notes.is_empty(), "{:?}", m.notes);
    }

    #[test]
    fn header_parser_parameters_and_shared_direction() {
        let m = &parse_verilog_modules(ACC8_V)[0];
        assert_eq!(port(m, "hit").width, 8, "NCH-1:0 with NCH = 8");
        let src = "// c\nmodule t #(parameter W = 4, parameter integer D = W*2) (\n  input wire clk, rst_n,\n  input [W-1:0] a, b, /* two */\n  output reg signed [D-1:0] y,\n  output logic [`UNKNOWN-1:0] z\n);\nendmodule\n";
        let m = &parse_verilog_modules(src)[0];
        assert_eq!(port(m, "rst_n").dir, PortDir::Input);
        assert_eq!(port(m, "a").width, 4);
        assert_eq!(port(m, "b").width, 4);
        assert_eq!(port(m, "y").width, 8);
        assert_eq!(port(m, "z").width, 1);
        assert_eq!(m.notes.len(), 1, "width fallback is noted");
    }

    #[test]
    fn header_parser_non_ansi_and_top_pick() {
        let src = "module sub(a, y);\n input [3:0] a;\n output y;\n assign y = ^a;\nendmodule\n\
                   module top(clk, d, q);\n  parameter N = 3;\n  input clk;\n  input [N:0] d;\n  output q;\n  reg q;\n  wire y;\n  sub u_sub (.a(d), .y(y));\n  always @(posedge clk) q <= y;\nendmodule\n";
        let mods = parse_verilog_modules(src);
        assert_eq!(mods.len(), 2);
        let (top, why) = pick_top_module(&mods, "").unwrap();
        assert_eq!(top.name, "top");
        assert!(why.is_none());
        assert_eq!(port(top, "d").width, 4);
        assert_eq!(port(top, "q").dir, PortDir::Output);
        assert_eq!(pick_top_module(&mods, "sub").unwrap().0.name, "sub");
        // old-style function declarations do not leak ports
        let f = "module f(input a, output b);\nfunction g; input x; begin g = x; end endfunction\nassign b = g(a);\nendmodule\n";
        assert_eq!(parse_verilog_modules(f)[0].ports.len(), 2);
    }

    #[test]
    fn quick_tb_connects_every_port_and_never_says_pass() {
        let m = &parse_verilog_modules(CRC8_V)[0];
        let (tb, _) = generate_quick_rtl_tb(m, Path::new("D:\\tmp\\w.vcd"), 64);
        for p in ["clk", "rst", "din", "sel", "dout", "par"] {
            assert!(tb.contains(&format!(".{0}({0})", p)), "{} connected", p);
        }
        assert!(tb.contains("always #5 clk = ~clk;"));
        assert!(tb.contains("reg [0:0] rst = 1'b1;"), "reset starts active");
        assert!(tb.contains("SIM DONE: 64 cycles (stimulus only, no self-checks)"));
        assert!(!tb.contains("PASS"));
        assert!(tb.contains("D:/tmp/w.vcd"));
    }

    #[test]
    fn reset_and_clock_names() {
        assert_eq!(reset_polarity("rst"), Some(true));
        assert_eq!(reset_polarity("reset"), Some(true));
        assert_eq!(reset_polarity("rst_n"), Some(false));
        assert_eq!(reset_polarity("resetn"), Some(false));
        assert_eq!(reset_polarity("nrst"), Some(false));
        assert_eq!(reset_polarity("i_rst"), Some(true));
        assert_eq!(reset_polarity("first"), None);
        assert_eq!(reset_polarity("burst_n"), None);
        assert!(is_clock_name("clk"));
        assert!(is_clock_name("sys_clk"));
        assert!(!is_clock_name("block"));
    }

    #[test]
    fn only_an_actual_differential_pair_shares_the_clock() {
        let json = r#"{"modules":{"top":{"ports":{"clk":{"direction":"input","bits":[2]},
            "clk_n":{"direction":"input","bits":[3]},"gpio":{"direction":"input","bits":[4]}},
            "cells":{"buffer":{"type":"IBUFDS","connections":{"I":[2],"IB":[3],"O":[5]}}}}}}"#;
        assert_eq!(differential_partner(json,"clk").as_deref(), Some("clk_n"));
        assert_eq!(differential_partner(json,"gpio"), None);
        assert_eq!(differential_partner(&json.replace("IBUFDS","IBUF"),"clk"), None);
        let inputs = [("clk_n".into(),1), ("clk".into(),1), ("gpio".into(),1)];
        let tb = check_tb_with_reset("demo",Some("routed"),&inputs,&[("led".into(),1)],
            "clk",32,2,None,Some("clk_n"),None);
        assert!(tb.contains("wire [0:0] clk_n = ~clk;"));
        assert!(!tb.contains("clk_n = {$random"));
        assert!(tb.contains("gpio = {$random"));
    }

    #[test]
    fn check_tb_obeys_design_reset_and_keeps_a_comparison_window() {
        let cfg = crate::core::parse_cfg_text("CHECK_RST=40  # fill the input shift register");
        let reset = check_reset_cycles(cfg.get("CHECK_RST").map(String::as_str)).unwrap();
        let ins = [("clk".into(), 1), ("rst".into(), 1), ("rst_n".into(), 1)];
        let tb = check_tb_with_reset("t", Some("__gate_t"), &ins, &[("q".into(), 4)], "clk", CHECK_CYCLES, reset, None, None, None);
        assert!(tb.contains("if (__cyc == 40) rst = 1'b0;"));
        assert!(tb.contains("if (__cyc == 40) rst_n = 1'b1;"));
        assert!(tb.contains("if (__cyc >= 56)"));
        assert_eq!(check_reset_cycles(None).unwrap(), 10);
        assert_eq!(check_reset_cycles(Some("0")).unwrap(), 0);
        for value in ["-1", "no", "1984", "4294967295"] {
            assert!(check_reset_cycles(Some(value)).is_err());
        }
    }

    #[test]
    #[ignore = "requires bundled Icarus Verilog"]
    fn automatic_configuration_replay_keeps_the_primary_and_supplemental_verdicts() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let dir = new_run_dir("config_replay").unwrap();
        let (tx, _rx) = std::sync::mpsc::channel();
        let cancel = AtomicBool::new(false);
        let ctx = Ctx { tx: &tx, repaint: &|| {}, cancel: &cancel };
        let run = |primary: &str, extra: &str, overlap: bool| {
            let plan = CheckPlan { samples: 3948, has_config: true, overlap };
            let mut tb = check_tb_with_reset(
                "rtl", Some("gate"), &[("mode".into(), 1)], &[("q".into(), 2)], "", CHECK_CYCLES,
                CHECK_RESET_CYCLES, overlap.then_some(plan.samples), None, None,
            );
            tb.push_str(&format!(r#"
module rtl(input mode, output [1:0] q);
    reg stable;
    initial stable = $test$plusargs("FPGAFLOW_STABLE_CONFIG");
    assign q = stable ? 2'b01 : {primary};
endmodule
module gate(input mode, output [1:0] q);
    reg stable;
    initial stable = $test$plusargs("FPGAFLOW_STABLE_CONFIG");
    assign q = stable ? {extra} : 2'b01;
endmodule
"#));
            fs::write(dir.join("check.v"), tb).unwrap();
            let compiled = tc.cmd(tc.iverilog.as_ref().unwrap()).current_dir(&dir)
                .args(["-g2012", "-s", "__check_tb", "-o", "check.vvp", "check.v"]).output().unwrap();
            assert!(compiled.status.success(), "{}", String::from_utf8_lossy(&compiled.stderr));
            let stable_log = dir.join("check_stable.log");
            let _ = fs::remove_file(&stable_log);
            let result = run_post_pnr_check(&tc, &ctx, tc.vvp.as_ref().unwrap(), &dir, plan).ok().unwrap();
            let log = fs::read_to_string(dir.join("check.log")).unwrap();
            (result, log.contains(CONFIG_NOTICE), stable_log.exists())
        };
        let (pass, notice, replay) = run("2'b01", "2'b00", true);
        assert!(pass.state == "pass" && !notice && !replay);
        let (all_unknown, notice, replay) = run("2'bxx", "2'b01", true);
        assert!(all_unknown.state == "not run" && !notice && !replay);
        let (late_fail, notice, replay) = run("(__check_tb.__cyc >= 1600 ? 2'b00 : 2'bx1)", "2'b01", true);
        assert!(late_fail.state == "fail" && notice && !replay);
        for overlap in [false, true] {
            let (pass, notice, replay) = run("2'bx1", "2'b01", overlap);
            assert!(pass.state == "pass" && notice == overlap && replay);
            assert!(pass.line.contains("50%") && pass.line.contains("configuration held at zero"));
            let (failed, notice, replay) = run("2'bx1", "2'b00", overlap);
            assert!(failed.state == "fail" && notice == overlap && replay);
            assert!(failed.line.contains("configuration inputs held at zero"));
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled Icarus Verilog"]
    fn check_bus_matches_bitwise_counts_for_all_four_state_pairs() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let dir = new_run_dir("check_bus").unwrap();
        let outputs = [("q".into(), 2), ("wide".into(), 97), ("single".into(), 1)];
        // Two four-state bits on each side give 256 combinations. Also
        // exercise a clean bus wider than a machine word and a scalar Z.
        let cycles = CHECK_WARMUP_CYCLES + 256;
        let mut tb = check_tb_with_reset("rtl", Some("gate"), &[], &outputs, "", cycles, 0, None, None, None);
        let mut reference = tb.clone();
        for (name, width) in &outputs {
            let fast = format!("        if (__rtl_{name} == __gate_{name}) __compared = __compared + {width};\n        else\n");
            assert_eq!(tb.matches(&fast).count(), usize::from(*width > 1));
            reference = reference.replace(&fast, "");
        }
        for (module, hi, lo) in [("rtl", "3:2", "1:0"), ("gate", "7:6", "5:4")] {
            let model = format!(r#"
module {module}(output [1:0] q, output [96:0] wide, output single);
  wire [7:0] t = __check_tb.__cyc - {CHECK_WARMUP_CYCLES};
  wire [3:0] states = 4'bzx10;
  assign q = {{states[t[{hi}]], states[t[{lo}]]}};
  assign wide = 97'h1fff;
  assign single = 1'bz;
endmodule
"#);
            tb.push_str(&model);
            reference.push_str(&model);
        }
        let run = |code: &str| {
            fs::write(dir.join("check.v"), code).unwrap();
            let compiled = tc.cmd(tc.iverilog.as_ref().unwrap()).current_dir(&dir)
                .args(["-g2012", "-s", "__check_tb", "-o", "check.vvp", "check.v"]).output().unwrap();
            assert!(compiled.status.success(), "{}", String::from_utf8_lossy(&compiled.stderr));
            let result = tc.cmd(tc.vvp.as_ref().unwrap()).current_dir(&dir).args(["-n", "check.vvp"]).output().unwrap();
            assert!(result.status.success());
            String::from_utf8(result.stdout).unwrap().lines()
                .filter(|l| l.starts_with("MISMATCH ") || l.starts_with("CHECK RESULT "))
                .map(str::to_owned).collect::<Vec<_>>()
        };
        let observed = run(&tb);
        assert_eq!(observed, run(&reference));
        assert_eq!(observed.len(), 6);
        assert_eq!(observed[5], format!("CHECK RESULT cycles={cycles} compared=25088 unknown=512 mismatches=192"));

        // With tri-state sources an RTL 'z' must match a 'z', and only 'x' stays unknown. Of the 256 states of q, 64 have
        // an RTL 'z' in each bit, and the netlist floats in a quarter of them. The scalar floats on both sides.
        let strict = |undriven: &[(&str, usize)]| {
            let ports = CheckPorts { floating: tristate::Floating::all_but(undriven), ..Default::default() };
            let mut text = check_tb_with_pads("rtl", Some("gate"), &[], &outputs, "", cycles, 0, None, None, Some(&ports), None);
            text.push_str(&tb[tb.find("\nmodule rtl").unwrap()..]);
            run(&text)
        };
        let compared = 256 * 98 + 2 * 192;
        let result = |compared: u32, unknown: u32, mismatches: u32, floating: u32| format!(
            "CHECK RESULT cycles={cycles} compared={compared} unknown={unknown} mismatches={mismatches} floating={floating}"
        );
        let all = strict(&[]);
        assert!(all.iter().any(|l| l.contains("RTL=z post-route=")), "{all:?}");
        assert_eq!(all[5], result(compared, 128, 2 * 144, 256 + 2 * 64));
        assert_eq!(strict(&[("q", 1)])[5], result(compared - 64, 128 + 64, 2 * 144 - 48, 256 + 64));
        assert_eq!(strict(&[("single", 0)])[5], result(compared - 256, 128 + 256, 2 * 144, 2 * 64));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled Yosys and Icarus"]
    fn compact_gate_wires_preserve_public_ports_and_debug_names() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let dir = new_run_dir("gate_names").unwrap();
        // A port shaped like a Yosys temporary must keep its name.
        fs::write(dir.join("dut.v"), r#"
module leaf(input [7:0] a, b, output [7:0] value);
    wire [7:0] named_input = a;
    (* keep *) wire [7:0] held = b;
    assign value = named_input ^ held;
endmodule
module dut(input [7:0] a, b, input _01_, output [7:0] y);
    wire [7:0] stage_for_waveform_inspection;
    leaf child(.a(a), .b(b), .value(stage_for_waveform_inspection));
    assign y = _01_ ? stage_for_waveform_inspection : b;
endmodule
"#).unwrap();
        fs::write(dir.join("empty.v"), "// no primitives\n").unwrap();
        let export = post_route_model_script("dut", "read_verilog empty.v");
        let script = format!("read_verilog dut.v; proc; write_json post_route.json; design -reset; {export}");
        let result = tc.cmd(tc.synth.as_ref().unwrap()).current_dir(&dir).args(["-q", "-p", &script]).output().unwrap();
        assert!(result.status.success(), "{}", String::from_utf8_lossy(&result.stderr));
        let debug = fs::read_to_string(dir.join("post_pnr.v")).unwrap();
        let check = fs::read_to_string(dir.join("gate_check.v")).unwrap();
        assert!(debug.contains("stage_for_waveform_inspection"));
        assert!(debug.contains("child.named_input"));
        assert!(debug.contains("child.held"));
        assert!(!check.contains("stage_for_waveform_inspection"));

        fs::write(dir.join("test.v"), r#"
module tb;
    reg [7:0] a, b;
    reg s;
    wire [7:0] debug_y, check_y;
    dut debug_dut(.a(a), .b(b), ._01_(s), .y(debug_y));
    __gate_dut check_dut(.a(a), .b(b), ._01_(s), .y(check_y));
    task compare;
        begin
            #1;
            if (debug_dut.\child.named_input !== a || debug_dut.\child.held !== b ||
                debug_dut.stage_for_waveform_inspection !== (a ^ b) ||
                debug_y !== (s ? (a ^ b) : b) || debug_y !== check_y) $fatal(1);
        end
    endtask
    initial begin
        a = 8'h5a; b = 8'h35; s = 0; compare;
        s = 1; compare;
        s = 1'bx; compare;
        b = 8'hzz; s = 0; compare;
        $display("PASS");
    end
endmodule
"#).unwrap();
        let cc = tc.cmd(tc.iverilog.as_ref().unwrap()).current_dir(&dir)
            .args(["-g2012", "-s", "tb", "-o", "test.vvp", "post_pnr.v", "gate_check.v", "test.v"]).output().unwrap();
        assert!(cc.status.success(), "{}", String::from_utf8_lossy(&cc.stderr));
        let run = tc.cmd(tc.vvp.as_ref().unwrap()).current_dir(&dir).args(["-n", "test.vvp"]).output().unwrap();
        assert!(run.status.success() && String::from_utf8_lossy(&run.stdout).contains("PASS"));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn check_tb_has_reset_window_and_bitwise_compare() {
        let ins = vec![("clk".to_string(), 1), ("din".to_string(), 40), ("rst_n".to_string(), 1)];
        let outs = vec![("q".to_string(), 8)];
        let tb = generate_check_tb("t", "__gate_t", &ins, &outs, "clk", 2000);
        for internal in ["integer cyc", " b,", "integer seed", "wire [7:0] rtl_q"] {
            assert!(!tb.contains(internal), "{} leaks into the port namespace", internal);
        }
        assert!(tb.contains("reg [0:0] rst_n = 1'b0;"));
        assert!(tb.contains("if (__cyc == 10) rst_n = 1'b1;"));
        assert!(tb.contains("din = {$random(__seed), $random(__seed)};"));
        assert!(tb.contains("__rtl_q[__b] === 1'bx"));
        assert!(tb.contains(".q(__gate_q)"));
        assert!(tb.contains("CHECK RESULT cycles=2000"));
    }

    #[test]
    fn constraints_round_trip() {
        let pcf = "set_io clk 21\nset_io -nowarn din[0] 1 # comment\nset_frequency clk 50\n";
        let a = parse_constraints_text("pcf", pcf);
        assert_eq!(a.pins.len(), 2);
        let (ok, lpf, _) = native_translate_constraints("pcf", "lpf", pcf);
        assert!(ok);
        let b = parse_constraints_text("lpf", &lpf);
        let (_, pdc, _) = native_translate_constraints("lpf", "pdc", &lpf);
        let c = parse_constraints_text("pdc", &pdc);
        let (_, pcf2, _) = native_translate_constraints("pdc", "pcf", &pdc);
        let d = parse_constraints_text("pcf", &pcf2);
        for x in [&b, &c, &d] {
            assert_eq!(x.pins, a.pins);
            assert_eq!(x.clocks.len(), 1);
            assert!((x.clocks["clk"] - 50.0).abs() < 1e-6);
        }
        assert_eq!(c.io_types.get("clk").map(String::as_str), Some("LVCMOS33"));
    }

    #[test]
    fn constraints_case_and_unicode_safe() {
        // the IO_TYPE offset must be found on the original text (non-ASCII before it)
        let lpf = "iobuf port \"é_pin\" io_type=LVCMOS18;\nlocate comp \"é_pin\" site \"A1\";\n";
        let c = parse_constraints_text("lpf", lpf);
        assert_eq!(c.io_types.get("é_pin").map(String::as_str), Some("LVCMOS18"));
        assert_eq!(c.pins.get("é_pin").map(String::as_str), Some("A1"));
        let (ok, out, log) = native_translate_constraints("pcf", "unknown", "set_io a 1\n");
        assert!(!ok);
        assert!(out.is_empty());
        assert!(log.contains("Unknown"));
    }

    #[test]
    fn device_resolution() {
        let rows = table();
        let (d, rest) = resolve_device(&rows, "hx1k").unwrap();
        assert_eq!((d.device.as_str(), rest.as_str()), ("iCE40HX1K", ""));
        let (d, rest) = resolve_device(&rows, "LCMXO2-2000HC-6BG256C").unwrap();
        assert_eq!((d.device.as_str(), rest.as_str()), ("LCMXO2-2000", "HC-6BG256C"));
        let (d, _) = resolve_device(&rows, "LIFCL-40-9BG400C").unwrap();
        assert_eq!(d.device, "LIFCL-40");
        // LCMXO2-2000 must not be taken for LCMXO2-200
        assert!(resolve_device(&rows, "LCMXO2-20000").is_err());
        assert!(resolve_device(&rows, "nosuchpart").is_err());
        let (d, _) = resolve_device(&rows, "LCMXO256").unwrap();
        assert_eq!(d.status, "blocked");
        assert!(!d.blocked_on.is_empty());
    }

    #[test]
    fn part_resolution() {
        let rows = table();
        let ice = dev(&rows, "iCE40HX1K");
        assert_eq!(resolve_part(ice, "", "hx1k", "TQ144", "", None).unwrap().package, "tq144");
        assert_eq!(resolve_part(ice, "-TQ144", "iCE40HX1K-TQ144", "", "", None).unwrap().package, "tq144");
        let err = resolve_part(ice, "", "hx1k", "qfp999", "", None).unwrap_err();
        assert!(err.contains("Valid packages") && err.contains("tq144"), "{}", err);
        assert!(resolve_part(ice, "", "hx1k", "", "", None).is_err(), "no silent default package");

        let ecp = dev(&rows, "LFE5U-25F");
        let p = resolve_part(ecp, "", "25k", "CABGA256", "", None).unwrap();
        assert_eq!((p.package.as_str(), p.speed.as_str()), ("CABGA256", "6"));
        assert_eq!(p.part, "LFE5U-25F-6BG256C");
        let p = resolve_part(ecp, "-8BG381C", "LFE5U-25F-8BG381C", "", "", None).unwrap();
        assert_eq!((p.package.as_str(), p.speed.as_str()), ("CABGA381", "8"));
        assert_eq!(resolve_part(ecp, "", "25k", "BG256", "", None).unwrap().package, "CABGA256");

        let xo2 = dev(&rows, "LCMXO2-2000");
        let parts: Vec<String> = [
            "LCMXO2-2000HC-4BG256C",
            "LCMXO2-2000HC-6BG256C",
            "LCMXO2-2000HC-6BG256I",
            "LCMXO2-2000HE-6BG256C",
            "LCMXO2-2000HC-6FTG256C",
            "LCMXO2-2000HC-6TG144C",
        ]
        .iter()
        .map(|s| s.to_string())
        .collect();
        let p = resolve_part(xo2, "HC-6BG256C", "LCMXO2-2000HC-6BG256C", "CABGA256", "", Some(&parts)).unwrap();
        assert_eq!((p.part.as_str(), p.package.as_str()), ("LCMXO2-2000HC-6BG256C", "CABGA256"));
        let p = resolve_part(xo2, "", "LCMXO2-2000", "FTBGA256", "", Some(&parts)).unwrap();
        assert_eq!(p.part, "LCMXO2-2000HC-6FTG256C");
        let p = resolve_part(xo2, "", "LCMXO2-2000", "FT256", "", Some(&parts)).unwrap();
        assert_eq!(p.package, "FTBGA256");
        let p = resolve_part(xo2, "", "LCMXO2-2000", "CABGA256", "", Some(&parts)).unwrap();
        assert_eq!(p.part, "LCMXO2-2000HC-6BG256C", "fastest, commercial, HC");
        // a user package with a full part number is honoured
        let p = resolve_part(xo2, "HC-6BG256C", "LCMXO2-2000HC-6BG256C", "TQFP144", "", Some(&parts)).unwrap();
        assert_eq!(p.part, "LCMXO2-2000HC-6TG144C");
        assert!(resolve_part(xo2, "", "LCMXO2-2000", "", "", Some(&parts)).unwrap_err().contains("needs a package"));

        let nx = dev(&rows, "LIFCL-40");
        let nparts: Vec<String> = ["LIFCL-40-7BG400C", "LIFCL-40-9BG400C", "LIFCL-40-9BG400CES", "LIFCL-40-9MG289C"]
            .iter()
            .map(|s| s.to_string())
            .collect();
        let p = resolve_part(nx, "", "LIFCL-40", "CSBGA289", "", Some(&nparts)).unwrap();
        assert_eq!(p.part, "LIFCL-40-9MG289C");
        let p = resolve_part(nx, "-9BG400C", "LIFCL-40-9BG400C", "", "", Some(&nparts)).unwrap();
        assert_eq!(p.package, "CABGA400");
        // fallbacks when nextpnr cannot list parts
        let p = resolve_part(nx, "", "LIFCL-40", "CABGA400", "", None).unwrap();
        assert_eq!(p.part, "LIFCL-40-9BG400C");
        let xo3 = dev(&rows, "LCMXO3LF-2100");
        let p = resolve_part(xo3, "", "LCMXO3LF-2100", "CABGA256", "", None).unwrap();
        assert_eq!(p.part, "LCMXO3LF-2100C-6BG256C");
        let xo2_4k = dev(&rows, "LCMXO2-4000");
        assert_eq!(normalize_package(xo2_4k, "FG484").as_deref(), Some("FPBGA484"));
        assert_eq!(normalize_package(xo2_4k, "QN84").as_deref(), Some("QFN84"));
        assert_eq!(normalize_package(xo2_4k, "MG184").as_deref(), Some("CSBGA184"));
        assert_eq!(normalize_package(dev(&rows, "LCMXO2-256"), "UMG64").as_deref(), Some("UCBGA64"));
        assert_eq!(normalize_package(dev(&rows, "LCMXO2-1200"), "UWG25").as_deref(), Some("WLCSP25"));
    }

    #[test]
    fn path_and_name_safety() {
        assert!(safe_rel_path("a.v").is_some());
        assert!(safe_rel_path("rtl/a.v").is_some());
        assert!(safe_rel_path("my file.v").is_some());
        assert!(safe_rel_path("../a.v").is_none());
        assert!(safe_rel_path("rtl/../../a.v").is_none());
        assert!(safe_rel_path("/etc/passwd").is_none());
        assert!(safe_rel_path("D:\\x.v").is_none());
        assert!(safe_rel_path("a\".v").is_none());
        assert!(valid_identifier("crc8"));
        assert!(valid_identifier("_t$1"));
        assert!(!valid_identifier("8bit"));
        assert!(!valid_identifier("top; shell"));
        assert!(!valid_identifier(""));
        let s = yosys_file_list(Path::new("/b"), &[PathBuf::from("/b/src/my file.v")]);
        assert_eq!(s, "\"src/my file.v\"");
    }

    #[test]
    fn build_history_finishes_pruning_before_lookup_even_on_staging_failure() {
        let root = new_run_dir("history").unwrap();
        for i in 0..=KEEP_RUN_DIRS {
            let dir = root.join(format!("build_{i}"));
            fs::create_dir_all(dir.join("src")).unwrap();
            fs::write(dir.join("src/top.v"), b"source").unwrap();
            if i == 1 {
                std::thread::sleep(Duration::from_millis(35));
            }
        }
        fs::create_dir(root.join("sim_0")).unwrap();
        fs::write(root.join("build_notes"), b"keep").unwrap();
        assert_eq!(expired_run_dirs(&root, "build").len(), 2);
        let current = prepare_build(&root, || create_run_dir(&root, "build")).unwrap();
        assert!(current.is_dir());
        assert!(!root.join("build_0").exists() && !root.join("build_1").exists());
        assert_eq!(expired_run_dirs(&root, "build").len(), 1);
        let failed: Result<(), ()> = prepare_build(&root, || Err(()));
        assert!(failed.is_err());
        assert!(expired_run_dirs(&root, "build").is_empty());
        assert!(root.join("sim_0").is_dir());
        assert_eq!(fs::read(root.join("build_notes")).unwrap(), b"keep");
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn pruning_keeps_the_folder_of_a_build_that_is_still_running() {
        let root = test_dir().unwrap();
        #[cfg(windows)]
        let mut other = Command::new("ping").args(["-n", "30", "127.0.0.1"]).stdout(Stdio::null()).spawn().unwrap();
        #[cfg(not(windows))]
        let mut other = Command::new("sleep").arg("30").spawn().unwrap();
        let active = root.join(format!("vendor_1_{}_0", other.id()));
        fs::create_dir(&active).unwrap();
        std::thread::sleep(Duration::from_millis(35));
        for i in 0..KEEP_RUN_DIRS {
            fs::create_dir(root.join(format!("vendor_2_{}_{i}", std::process::id()))).unwrap();
        }
        let running = expired_run_dirs(&root, "vendor");
        other.kill().unwrap();
        other.wait().unwrap();
        assert_eq!(running.len(), 1);
        assert!(!running.contains(&active));
        assert!(expired_run_dirs(&root, "vendor").contains(&active));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn run_dirs_are_unique() {
        let a = new_run_dir("unique").unwrap();
        let b = new_run_dir("unique").unwrap();
        assert_ne!(a, b);
        let _ = fs::remove_dir_all(a);
        let _ = fs::remove_dir_all(b);
    }

    #[test]
    fn verilog_numbers() {
        assert_eq!(parse_verilog_number("8'd5"), Some(5));
        assert_eq!(parse_verilog_number("32'hffff_ffff"), Some(0xffff_ffff));
        assert_eq!(parse_verilog_number("'b101"), Some(5));
        assert_eq!(parse_verilog_number("12"), Some(12));
        assert_eq!(parse_verilog_number("4'bxx01"), None);
    }

    #[test]
    fn data_files_are_copied() {
        let proj = test_dir().unwrap();
        fs::create_dir_all(proj.join("mem")).unwrap();
        fs::create_dir_all(proj.join("build")).unwrap();
        fs::write(proj.join("rom.hex"), "00\n").unwrap();
        fs::write(proj.join("mem").join("ram.MEM"), "0\n").unwrap();
        fs::write(proj.join("build").join("old.hex"), "0\n").unwrap();
        fs::write(proj.join("top.v"), "module top; endmodule\n").unwrap();
        let dst = test_dir().unwrap();
        assert_eq!(copy_data_files(&proj, &[&dst]), 2);
        assert!(dst.join("rom.hex").is_file());
        assert!(dst.join("mem").join("ram.MEM").is_file());
        assert!(!dst.join("top.v").exists());
        assert!(!dst.join("build").exists());
        let _ = fs::remove_dir_all(proj);
        let _ = fs::remove_dir_all(dst);
    }

    #[test]
    #[ignore = "requires Yosys"]
    fn synthesis_export_only_prunes_unreferenced_black_boxes() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let dir = new_run_dir("synth_netlist").unwrap();
        fs::write(dir.join("cells.v"), r#"
            (* blackbox *) module unused(input i, output o); endmodule
            (* blackbox *) module used(input i, output o); endmodule
            module inner(input d, output q); used leaf (.i(d),.o(q)); endmodule
            module top(input d, output q); inner child (.d(d),.q(q)); endmodule
        "#).unwrap();
        let mut cmd = tc.cmd(tc.synth.as_ref().unwrap());
        cmd.current_dir(&dir).args(["-q", "-p", &format!(
            "read_verilog cells.v; hierarchy -top top; write_json original.json; {WRITE_SYNTH_NETLIST}"
        )]);
        let result = run_quiet(cmd, None, Some(Duration::from_secs(20)));
        assert!(result.success(), "{}", result.output);
        let read = |name| serde_json::from_slice::<Value>(&fs::read(dir.join(name)).unwrap()).unwrap();
        let mut original = read("original.json");
        let slim = read("synth.json");
        assert!(original["modules"].as_object_mut().unwrap().remove("unused").is_some());
        assert!(slim["modules"]["used"]["ports"]["o"].is_object());
        assert_eq!(original, slim);
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn formal_pins_use_binary_values_and_explicit_wide_lut_selection() {
        let defs = IO_STUBS_V.split_once("`ifdef FPGAFLOW_FORMAL").unwrap().1;
        let formal = defs.split_once("`else").unwrap().0;
        for kind in ["PD", "PU", "TRELLIS"] {
            assert!(formal.contains(&format!("`define FPGA_{kind}(pin) pin")));
        }
        assert!(IO_STUBS_V.replace("\r\n", "\n").contains(
            "`ifdef FPGAFLOW_FORMAL\n  wire use_l6 = IS_Z1 || FPGAFLOW_L6;"
        ));
    }

    #[test]
    fn unrouted_defaults_follow_the_models() {
        let ecp5 = stub_unrouted_defaults(false);
        let xo = stub_unrouted_defaults(true);
        let get = |m: &HashMap<String, Vec<(String, &'static str)>>, cell: &str, pin: &str| {
            m.get(cell).and_then(|v| v.iter().find(|(p, _)| p == pin).map(|(_, k)| *k))
        };
        assert_eq!(get(&ecp5, "TRELLIS_COMB", "A"), Some("1"));
        assert_eq!(get(&xo, "TRELLIS_COMB", "A"), Some("0"));
        assert_eq!(get(&ecp5, "TRELLIS_COMB", "FCI"), Some("0"));
        assert_eq!(get(&ecp5, "TRELLIS_FF", "CE"), Some("1"));
        assert_eq!(get(&ecp5, "TRELLIS_FF", "LSR"), Some("0"));
        assert_eq!(get(&ecp5, "ICESTORM_LC", "CEN"), Some("1"));
        assert_eq!(get(&ecp5, "ICESTORM_LC", "I3"), Some("0"));
        assert_eq!(get(&ecp5, "ICESTORM_LC", "CIN"), Some("0"));
        assert_eq!(get(&ecp5, "TRELLIS_IO", "T"), Some("0"));
        assert_eq!(get(&xo, "TRELLIS_IO", "T"), Some("0"));
    }

    #[test]
    fn synthesis_interface_keeps_pin_widths_and_simulation_directions_together() {
        let netlist = serde_json::json!({"modules": {
            "helper": {"ports": {"clk": {"direction": "input"}}, "cells": {}},
            "top": {
                "attributes": {"top": "0001"},
                "ports": {
                    "z": {"direction": "output", "bits": [7, 8]},
                    "bus": {"direction": "inout", "bits": [5, 6]},
                    "d": {"direction": "input", "bits": [3, 4]},
                    "clk": {"bits": [2]}
                },
                "cells": {"alu": {"type": "SB_CARRY"}}
            }
        }});
        let interface = synth_interface(Some(&netlist), "missing", "ice40", "hx1k");
        assert_eq!(interface.top, "top");
        assert_eq!(interface.resources, routing::Resources::Carry);
        assert_eq!(interface.ports, vec![
            ("bus".into(), 2), ("clk".into(), 1), ("d".into(), 2), ("z".into(), 2),
        ]);
        assert_eq!(interface.check_ports.inputs, vec![("clk".into(), 1), ("d".into(), 2)]);
        assert_eq!(interface.check_ports.outputs, vec![("z".into(), 2)]);
        assert_eq!(interface.check_ports.inouts, vec!["bus"]);
        let preferred = synth_interface(Some(&netlist), "helper", "ice40", "hx1k");
        assert_eq!(preferred.top, "helper");
        assert_eq!(preferred.resources, routing::Resources::Logic);
        assert_eq!(preferred.check_ports.inputs, vec![("clk".into(), 1)]);
        assert!(preferred.check_ports.outputs.is_empty());
        let missing = synth_interface(None, "fallback", "ice40", "hx1k");
        assert_eq!(missing.top, "fallback");
        assert!(missing.check_ports.outputs.is_empty());
    }

    #[test]
    fn only_the_unused_default_nexus_pad_control_is_omitted() {
        use serde_json::json;
        let dir = new_run_dir("nexus_pad").unwrap();
        let out = dir.join("check.json");
        let pad = json!({
            "type":"SEIO18_CORE",
            "parameters":{"DOLPMUX":"1 ", "TMUX":"0 "},
            "port_directions":{"DOLP":"input","B":"inout","I":"input"},
            "connections":{"DOLP":[],"B":[3],"I":[5]}
        });
        let mut cells = json!({
            "default":pad, "connected":pad, "other_mux":pad, "other_type":pad, "wrong_direction":pad
        });
        cells["connected"]["connections"]["DOLP"] = json!([7]);
        cells["other_mux"]["parameters"]["DOLPMUX"] = json!("0 ");
        cells["other_type"]["type"] = json!("CUSTOM_PAD");
        cells["wrong_direction"]["port_directions"]["DOLP"] = json!("output");
        let netlist = json!({"modules":{"top":{"cells":cells}}});
        for routed in [false, true] {
            let (_, text) = tie_unrouted_inputs(netlist.clone(), &out, false, routed).unwrap();
            let mut expected = netlist.clone();
            if routed {
                let cell = &mut expected["modules"]["top"]["cells"]["default"];
                cell["parameters"] = json!({"TMUX":"0 "});
                cell["connections"] = json!({"B":[3],"I":[5]});
                cell["port_directions"] = json!({"B":"inout","I":"input"});
            }
            assert_eq!(serde_json::from_str::<Value>(&text).unwrap(), expected);
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn verification_keeps_logic_and_export_keeps_winning_route() {
        use serde_json::json;
        let dir = new_run_dir("winning_netlist").unwrap();
        let seed = dir.join("s7_post.json");
        let mut original = json!({"modules":{"top":{
            "cells":{},
            "netnames":{
                "bus":{"bits":[9,7],"attributes":{"ROUTING":"X1/Y1;wire;pip","src":"top.v:21","init":"10"}},
                "alias":{"bits":[7],"attributes":{"keep":"1"}},
                "plain":{"bits":[9]}
            }
        }}});
        let raw = serde_json::to_vec_pretty(&original).unwrap();
        fs::write(&seed, &raw).unwrap();
        let text = prepare_winning_netlist(&seed, &dir, false).unwrap().unwrap();
        assert_eq!(fs::read(dir.join("post_pnr.json")).unwrap(), raw);
        assert_eq!(fs::read(&seed).unwrap(), raw);
        assert_eq!(fs::read_to_string(dir.join("post_route.json")).unwrap(), text);
        let (_, gold) = tie_unrouted_inputs(original.clone(), &dir.join("gold.json"), false, false).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&gold).unwrap(), original);
        original["modules"]["top"]["netnames"]["bus"]["attributes"]["ROUTING"] = json!("");
        assert_eq!(serde_json::from_str::<Value>(&text).unwrap(), original);
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn winning_netlist_distinguishes_export_errors_from_invalid_json() {
        let dir = new_run_dir("invalid_netlist").unwrap();
        let seed = dir.join("s1_post.json");
        assert!(prepare_winning_netlist(&seed, &dir, false).is_err());
        fs::write(&seed, b"invalid").unwrap();
        assert!(prepare_winning_netlist(&seed, &dir, false).unwrap().is_err());
        let raw = dir.join("post_pnr.json");
        assert_eq!(fs::read(&raw).unwrap(), b"invalid");
        fs::remove_file(&raw).unwrap();
        fs::create_dir(&raw).unwrap();
        fs::write(&seed, b"{}").unwrap();
        assert!(prepare_winning_netlist(&seed, &dir, false).is_err());
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn unrouted_lut_inputs_are_tied() {
        let dir = test_dir().unwrap();
        let inp = dir.join("in.json");
        fs::write(
            &inp,
            r#"{"modules":{"t":{"cells":{"c":{"type":"TRELLIS_COMB","parameters":{"MODE":"CCU2"},"port_directions":{"A":"input"},"connections":{"A":[5],"B":[]}},"f":{"type":"TRELLIS_FF","connections":{}}}}}}"#,
        )
        .unwrap();
        let out = dir.join("out.json");
        let (count, text) = tie_unrouted_inputs(read_netlist(&inp).unwrap(), &out, false, true).unwrap();
        assert_eq!(count, 6);
        assert_eq!(text, fs::read_to_string(&out).unwrap());
        let v: Value = serde_json::from_str(&fs::read_to_string(&out).unwrap()).unwrap();
        let c = &v["modules"]["t"]["cells"]["c"]["connections"];
        assert_eq!(c["A"], serde_json::json!([5]));
        assert_eq!(c["D"], serde_json::json!(["1"]));
        assert_eq!(c["FCI"], serde_json::json!(["0"]));
        assert!(v["modules"]["t"]["cells"]["f"]["connections"].get("A").is_none());
        assert_eq!(v["modules"]["t"]["cells"]["f"]["connections"]["CE"], serde_json::json!(["1"]));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn only_a_system_project_uses_the_combinational_mapping_check() {
        let files = |names: &[&str]| names.iter().map(|n| Path::new("src").join(n)).collect::<Vec<_>>();
        assert_eq!(ice40_mapping(&files(&["top.v", "picorv32.v"])), "-abc9 -dff");
        assert_eq!(ice40_mapping(&files(&["top.v", "ff_system_core.v"])), "-abc9");
    }

    #[test]
    fn icetime_figure() {
        assert_eq!(parse_icetime_mhz("Total path delay: 5.39 ns (185.59 MHz)\n"), Some(185.59));
    }

    #[test]
    fn constraint_parser_handles_pcf_flags_lpf_units_nonfinite_and_nested_brackets() {
        // B-2: PCF flags with values must not shift port/pin names.
        let pcf = "set_io -pullup yes led 39\n\
                   set_io -nowarn -pullup_resistor 10K -io_std SB_LVCMOS btn[0] 40\n\
                   set_frequency clk NaN\n\
                   set_frequency clk2 inf\n\
                   set_frequency clk3 -50\n\
                   set_frequency ok_clk 48.0\n";
        let c = parse_constraints_text("pcf", pcf);
        assert_eq!(c.pins.get("led").map(String::as_str), Some("39"));
        assert_eq!(c.pins.get("btn[0]").map(String::as_str), Some("40"));
        assert!(!c.pins.contains_key("yes"));
        assert!(!c.clocks.contains_key("clk"));
        assert!(!c.clocks.contains_key("clk2"));
        assert!(!c.clocks.contains_key("clk3"));
        assert_eq!(c.clocks.get("ok_clk"), Some(&48.0));

        // B-2: LPF units (NS/PS/US/KHZ/HZ/GHZ/MHZ) and non-finite rejection.
        let lpf = "FREQUENCY PORT \"c_ns\" 20.0 NS;\n\
                   FREQUENCY PORT \"c_khz\" 50000 KHZ;\n\
                   FREQUENCY PORT \"c_hz\" 25000000 HZ;\n\
                   FREQUENCY PORT \"c_ghz\" 0.1 GHZ;\n\
                   PERIOD PORT \"c_per\" 25.0 NS;\n\
                   FREQUENCY PORT \"c_nan\" NaN MHZ;\n\
                   FREQUENCY PORT \"c_neg\" -10 MHZ;\n";
        let l = parse_constraints_text("lpf", lpf);
        assert!((l.clocks["c_ns"] - 50.0).abs() < 1e-6, "{:?}", l.clocks);
        assert!((l.clocks["c_khz"] - 50.0).abs() < 1e-6, "{:?}", l.clocks);
        assert!((l.clocks["c_hz"] - 25.0).abs() < 1e-6, "{:?}", l.clocks);
        assert!((l.clocks["c_ghz"] - 100.0).abs() < 1e-6, "{:?}", l.clocks);
        assert!((l.clocks["c_per"] - 40.0).abs() < 1e-6, "{:?}", l.clocks);
        assert!(!l.clocks.contains_key("c_nan"));
        assert!(!l.clocks.contains_key("c_neg"));

        // B-2: Unbraced nested brackets in [get_ports din[0]] and non-finite period.
        let pdc = "ldc_set_location -site {A1} [get_ports din[0]]\n\
                   create_clock -period inf [get_ports bad_clk]\n\
                   create_clock -period 10 [get_ports bus_clk[1]]\n";
        let p = parse_constraints_text("pdc", pdc);
        assert_eq!(p.pins.get("din[0]").map(String::as_str), Some("A1"));
        assert!(!p.clocks.contains_key("bad_clk"));
        assert!((p.clocks["bus_clk[1]"] - 100.0).abs() < 1e-6);
    }

    #[test]
    fn const_eval_and_auto_tb_resist_dos_and_overflow() {
        // V-SEC-07: $clog2 must not hang or overflow for huge values > 2^62.
        let src_clog2 = "module t #(parameter A = $clog2(5000000000000000000), parameter B = $clog2(9223372036854775807), parameter C = $clog2(1), parameter D = $clog2(8)) (input [A-1:0] a, input [B-1:0] b, input [C:0] c, input [D-1:0] d); endmodule";
        let mods = parse_verilog_modules(src_clog2);
        assert_eq!(mods.len(), 1);
        assert_eq!(mods[0].ports[0].width, 63);
        assert_eq!(mods[0].ports[1].width, 63);
        assert_eq!(mods[0].ports[2].width, 1);
        assert_eq!(mods[0].ports[3].width, 3);

        // V-SEC-07: Deep paren & unary nesting must not stack overflow.
        let deep_parens = format!("module p #(parameter W = {}1{}) (input [W:0] x); endmodule", "(".repeat(2000), ")".repeat(2000));
        let _ = parse_verilog_modules(&deep_parens);
        let deep_unary = format!("module u #(parameter W = {}1) (input [W:0] x); endmodule", "-".repeat(2000));
        let _ = parse_verilog_modules(&deep_unary);

        // V-SEC-07: Range overflow and wide port must not panic or OOM in generate_quick_rtl_tb.
        let huge = "module h(input clk, input [1000000000:0] huge_bus, output y); endmodule";
        let mods = parse_verilog_modules(huge);
        let (tb, notes) = generate_quick_rtl_tb(&mods[0], Path::new("wave.vcd"), 10);
        assert!(tb.len() < 4096, "auto TB allocated too much: {} bytes", tb.len());
        assert!(tb.contains("huge_bus = 0;"));
        assert!(notes.iter().any(|n| n.contains("exceeds")));
    }

    /// A link to a folder. Windows lets every user create a junction.
    fn link_folder(target: &Path, link: &Path) {
        #[cfg(unix)]
        std::os::unix::fs::symlink(target, link).unwrap();
        #[cfg(windows)]
        assert!(Command::new("cmd").args(["/c", "mklink", "/J"]).arg(link).arg(target).stdout(Stdio::null()).status().unwrap().success());
    }

    #[test]
    fn a_project_uses_shared_sources_links_and_unusual_names() {
        let dir = new_run_dir("gather_shared").unwrap();
        let (proj, common, src_dir) = (dir.join("proj"), dir.join("common"), dir.join("out"));
        for folder in [&proj, &common, &src_dir] {
            fs::create_dir(folder).unwrap();
        }
        fs::write(common.join("acc.v"), "module acc; endmodule\n").unwrap();
        fs::write(common.join("rom.hex"), "00\n").unwrap();
        fs::write(proj.join("notes;old.v"), "module old; endmodule\n").unwrap();
        link_folder(&common, &proj.join("rtl"));
        let req = BuildRequest { design_dir: Some(proj.clone()), ..Default::default() };
        let names = |listed: &str| {
            let cfg = HashMap::from([("SRCS".to_string(), listed.to_string())]);
            let mut staging = reuse::Staging::default();
            let found = gather_sources(&req, &cfg, &src_dir, &mut staging);
            staging.finish(|| ());
            match found {
                Ok(s) => s.hdl_v.iter().map(|p| p.file_name().unwrap().to_string_lossy().to_string()).collect::<Vec<_>>().join(" "),
                Err(Stop::Refused(why)) => why,
                Err(_) => unreachable!(),
            }
        };
        let full = common.join("acc.v");
        if !full.to_string_lossy().contains(char::is_whitespace) {
            assert_eq!(names(&full.to_string_lossy()), "acc.v");
        }
        assert_eq!(names("../common/acc.v"), "acc.v");
        assert_eq!(names("rtl/acc.v"), "acc.v");
        assert_eq!(names(""), "notes;old.v");
        assert_eq!(copy_data_files(&proj, &[&src_dir]), 1);
        assert!(src_dir.join("rtl/rom.hex").is_file());
        assert!(names("a\"b.v").contains("quote"));
        for program in ["evil.vpi", "evil.cpp", "evil.V.vpi", "evil"] {
            fs::write(proj.join(program), "module acc; endmodule\n").unwrap();
            assert!(names(&format!("rtl/acc.v {program}")).contains("not an HDL file"), "{program}");
        }
        fs::write(proj.join("DEFS.VH"), "\n").unwrap();
        assert_eq!(names("DEFS.VH rtl/acc.v"), "DEFS.VH acc.v");
        #[cfg(windows)]
        {
            for remote in ["//server/share/acc.v", r"\\server\share\acc.v", r"\\?\UNC\server\share\acc.v", r"\/server/share/acc.v", r"\\.\pipe\acc.v"] {
                assert!(names(remote).contains("network share"), "{remote}");
            }
            assert!(names("rtl/acc.v:hidden").contains("colon"));
            assert!(names("C:acc.v").contains("in full"));
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn extra_constraints_join_the_files_of_a_project() {
        let dir = new_run_dir("gather_extra").unwrap();
        let (proj, src_dir) = (dir.join("proj"), dir.join("src"));
        fs::create_dir_all(&proj).unwrap();
        fs::create_dir_all(&src_dir).unwrap();
        fs::write(proj.join("top.v"), "module top(input clk, output y); endmodule\n").unwrap();
        fs::write(proj.join("defs.vh"), "`define X 1\n").unwrap();
        fs::write(proj.join("pins.pcf"), "set_io clk 1\n").unwrap();
        let req = BuildRequest {
            design_dir: Some(proj),
            extra_constraints: vec![("pins.pcf".into(), "set_io y 2\n".into())],
            ..Default::default()
        };
        let mut staging = reuse::Staging::default();
        let gathered = gather_sources(&req, &HashMap::new(), &src_dir, &mut staging).ok().unwrap();
        staging.finish(|| ());
        assert_eq!(gathered.hdl_v.len(), 1);
        assert_eq!(gathered.cons.len(), 2);
        for file in ["defs.vh", "pins.pcf", "extra_0_pins.pcf"] {
            assert!(src_dir.join(file).is_file(), "{file}");
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[cfg(unix)]
    #[test]
    fn a_run_folder_belongs_to_this_user_alone() {
        use std::os::unix::fs::{chown, PermissionsExt};
        let dir = create_run_dir(&std::env::temp_dir(), "private_dir").unwrap();
        let path = dir.join("runs");
        private_dir(&path).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o777)).unwrap();
        private_dir(&path).unwrap();
        assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o700);
        // A link that somebody else prepared, also to a folder of this user.
        let link = dir.join("link");
        link_folder(&path, &link);
        assert!(private_dir(&link).unwrap_err().to_string().contains("TMPDIR"));
        fs::write(dir.join("file"), "").unwrap();
        assert!(private_dir(&dir.join("file")).is_err());
        // Only root can give a folder away.
        if chown(&path, Some(54321), None).is_ok() {
            assert!(private_dir(&path).unwrap_err().to_string().contains("not a folder of this user"));
        }
        assert!(native_run_root().unwrap().to_string_lossy().contains("fpgaflow_runs_"));
        fs::remove_dir_all(dir).unwrap();
    }

    /// Starts a program that writes the file `late` in `dir` after one second, from a process below the tool.
    #[cfg(unix)]
    fn late_writer(dir: &Path) -> Command {
        let mut cmd = Command::new("sh");
        cmd.current_dir(dir).args(["-c", "(sleep 1; echo > late) & echo started; wait"]);
        cmd
    }

    #[cfg(unix)]
    #[test]
    fn stopping_a_tool_ends_what_it_started_and_nothing_else() {
        let dir = create_run_dir(&std::env::temp_dir(), "stop_group").unwrap();
        fs::create_dir(dir.join("other")).unwrap();
        let mut other = late_writer(&dir.join("other")).stdout(Stdio::null()).spawn().unwrap();
        let result = run_quiet(late_writer(&dir), None, Some(Duration::from_millis(300)));
        assert_eq!(result.end, ProcEnd::TimedOut);
        assert!(other.wait().unwrap().success());
        std::thread::sleep(Duration::from_millis(1000));
        assert!(!dir.join("late").exists());
        assert!(dir.join("other/late").exists());
        fs::remove_dir_all(dir).unwrap();
    }

    /// The program that the next test starts and interrupts.
    #[cfg(unix)]
    #[test]
    fn interrupted_program() {
        if let Some(dir) = std::env::var_os("INTERRUPTED") {
            run_proc(late_writer(Path::new(&dir)), None, None, &mut |line| eprintln!("{line}"));
        }
    }

    #[cfg(unix)]
    #[test]
    fn ctrl_c_also_ends_the_running_tools() {
        use std::os::unix::process::ExitStatusExt;
        let dir = create_run_dir(&std::env::temp_dir(), "ctrl_c").unwrap();
        let mut program = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "engine::tests::interrupted_program", "--nocapture"])
            .env("INTERRUPTED", &dir).stdout(Stdio::null()).stderr(Stdio::piped()).spawn().unwrap();
        let mut started = String::new();
        BufReader::new(program.stderr.take().unwrap()).read_line(&mut started).unwrap();
        assert_eq!(started, "started\n");
        // SAFETY: a plain system call. SIGINT is 2.
        assert_eq!(unsafe { kill(program.id() as i32, 2) }, 0);
        assert_eq!(program.wait().unwrap().signal(), Some(2));
        std::thread::sleep(Duration::from_millis(1500));
        assert!(!dir.join("late").exists());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn vhdl_synth_detection_honors_srcs_and_ignores_vhdl_testbenches() {
        let dir = new_run_dir("vhdl_synth_check").unwrap();
        // Pure Verilog design with a VHDL testbench must NOT require GHDL for synthesis.
        fs::write(dir.join("design.cfg"), "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=demo\n").unwrap();
        fs::write(dir.join("demo.v"), "module demo(input clk, output reg q); always @(posedge clk) q <= ~q; endmodule\n").unwrap();
        fs::write(dir.join("tb_demo.vhd"), "entity tb_demo is end entity;\n").unwrap();
        assert!(!project_needs_vhdl_synth(&dir));

        // Explicit SRCS listing only Verilog ignores an unused VHDL file in the folder.
        fs::write(dir.join("unused.vhd"), "entity unused is end entity;\n").unwrap();
        assert!(project_needs_vhdl_synth(&dir), "without SRCS, non-tb VHDL file triggers GHDL");
        fs::write(dir.join("design.cfg"), "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=demo\nSRCS=demo.v\n").unwrap();
        assert!(!project_needs_vhdl_synth(&dir), "explicit SRCS excluding VHDL must not require GHDL");

        // Explicit SRCS including VHDL requires GHDL.
        fs::write(dir.join("design.cfg"), "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=demo\nSRCS=demo.v unused.vhd\n").unwrap();
        assert!(project_needs_vhdl_synth(&dir));

        let _ = fs::remove_dir_all(&dir);
    }

    fn cmd_env(cmd: &Command, key: &str) -> Option<PathBuf> {
        cmd.get_envs()
            .find(|(k, _)| *k == std::ffi::OsStr::new(key))
            .and_then(|(_, v)| v.map(PathBuf::from))
    }

    fn fake_toolchain(root: &Path, ghdl: Option<PathBuf>) -> NativeToolchain {
        NativeToolchain {
            root: root.to_path_buf(),
            bin_dir: root.join("bin"),
            share_dir: root.join("share"),
            synth: Some(root.join("bin").join("yosys")),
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
            ghdl,
        }
    }

    #[test]
    fn ghdl_prefix_only_set_for_flat_portable_layout() {
        let dir = new_run_dir("ghdl_prefix").unwrap();
        let portable = dir.join("portable");
        let portable_ghdl = portable.join("bin").join("ghdl");
        let portable_lib = portable.join("lib").join("ghdl");
        fs::create_dir_all(portable.join("bin")).unwrap();
        fs::create_dir_all(portable_lib.join("ieee")).unwrap();
        fs::create_dir_all(portable_lib.join("std")).unwrap();
        fs::write(&portable_ghdl, "").unwrap();

        // Portable/bundled layout: <root>/lib/ghdl/{ieee,std} -> sets GHDL_PREFIX.
        assert_eq!(ghdl_prefix_dir(&portable_lib), Some(portable_lib.clone()));
        assert_eq!(
            cmd_env(&simulator_command("ghdl", &portable_ghdl), "GHDL_PREFIX"),
            Some(portable_lib.clone())
        );
        let tc_portable = fake_toolchain(&portable, Some(portable_ghdl.clone()));
        assert_eq!(
            cmd_env(&tc_portable.cmd(&portable_ghdl), "GHDL_PREFIX"),
            Some(portable_lib.clone())
        );
        assert_eq!(
            cmd_env(&panel_simulator(Some(&tc_portable), "ghdl").unwrap(), "GHDL_PREFIX"),
            Some(portable_lib.clone())
        );
        // Non-GHDL tools in the same toolchain do not receive GHDL_PREFIX.
        assert_eq!(
            cmd_env(&tc_portable.cmd(tc_portable.synth.as_ref().unwrap()), "GHDL_PREFIX"),
            None
        );

        // Partial lib/ghdl (missing std or ieee, or file instead of dir) -> does NOT set GHDL_PREFIX.
        let partial = dir.join("partial");
        fs::create_dir_all(partial.join("lib/ghdl/ieee")).unwrap();
        fs::write(partial.join("lib/ghdl/std"), "").unwrap();
        assert_eq!(ghdl_prefix_dir(&partial.join("lib/ghdl")), None);
        assert_eq!(ghdl_prefix_for_exe(&partial.join("bin/ghdl")), None);

        // Debian/Ubuntu system layout: <root>/lib/ghdl/mcode/{ieee,std} without direct ieee/std.
        let sys = dir.join("sys_usr");
        let sys_ghdl = sys.join("bin").join("ghdl");
        fs::create_dir_all(sys.join("bin")).unwrap();
        fs::create_dir_all(sys.join("lib/ghdl/mcode/ieee")).unwrap();
        fs::create_dir_all(sys.join("lib/ghdl/mcode/std")).unwrap();
        fs::write(&sys_ghdl, "").unwrap();

        assert_eq!(ghdl_prefix_dir(&sys.join("lib/ghdl")), None);
        assert_eq!(
            cmd_env(&simulator_command("ghdl", &sys_ghdl), "GHDL_PREFIX"),
            None
        );

        // System GHDL used alongside a toolchain without bundled lib/ghdl -> unset.
        let bare_tc_root = dir.join("bare_tc");
        fs::create_dir_all(bare_tc_root.join("bin")).unwrap();
        let tc_bare = fake_toolchain(&bare_tc_root, Some(sys_ghdl.clone()));
        assert_eq!(cmd_env(&tc_bare.cmd(&sys_ghdl), "GHDL_PREFIX"), None);
        assert_eq!(
            cmd_env(&panel_simulator(Some(&tc_bare), "ghdl").unwrap(), "GHDL_PREFIX"),
            None
        );

        // System GHDL must NOT inherit an unrelated bundled toolchain's lib/ghdl.
        let tc_mixed = fake_toolchain(&portable, Some(sys_ghdl.clone()));
        assert_eq!(cmd_env(&tc_mixed.cmd(&sys_ghdl), "GHDL_PREFIX"), None);
        assert_eq!(
            cmd_env(&panel_simulator(Some(&tc_mixed), "ghdl").unwrap(), "GHDL_PREFIX"),
            None
        );

        let _ = fs::remove_dir_all(&dir);
    }
}
