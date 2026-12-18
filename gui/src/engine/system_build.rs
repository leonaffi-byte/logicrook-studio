// SPDX-License-Identifier: MPL-2.0
//! The part of a build that only projects with a `system.json` need.

use super::*;
use crate::system::{self, Hex, Options, PrepareError, Prepared, System, HEX_FILE};

/// Checks and prepares a system project. Returns None for every other project.
pub(super) fn prepare<R: Fn()>(
    tc: &NativeToolchain, ctx: &Ctx<'_, R>, req: &BuildRequest, top: &str, device: &str,
) -> Result<Option<Prepared>, Stop> {
    let project = match &req.design_dir {
        Some(dir) if req.custom_files.is_empty() && System::exists(dir) => dir,
        _ if req.no_program => return Err(Stop::Refused("--no-program is for a project with a system.json.".into())),
        _ => return Ok(None),
    };
    let options = Options {
        blocks: &|s| system::read_blocks(tc, project, s, ctx.cancel),
        find: &|| system::find_compiler(req.compiler.as_deref()),
        no_program: req.no_program,
        log: &|line| ctx.log(line),
    };
    system::prepare_build(project, top, device, &options, ctx.cancel).map(Some).map_err(|e| match e {
        _ if ctx.cancelled() => Stop::Cancelled,
        PrepareError::Refused(why) => Stop::Refused(why),
        PrepareError::Cancelled => Stop::Cancelled,
        PrepareError::Failed(list) => {
            for line in list.lines() {
                ctx.log(format!("  {line}"));
            }
            let why = "the C program has errors";
            Stop::BuildFailed(Box::new(BuildReport { notes: vec![why.into()], ..Default::default() }), why.into())
        }
    })
}

/// A system for the virtual board.
pub struct SystemSimulation {
    pub project: PathBuf,
    pub board: String,
    pub top: String,
    /// The pins of the blocks.
    pub pins: Vec<system::Pin>,
    /// The same system with the analyzer attached.
    pub scope: Option<Simulation>,
    /// Compiler output and warnings.
    pub notes: Vec<String>,
}

/// Prepares a system project for the virtual board by the rules of a build, with the analyzer if
/// the request has settings for it.
pub fn system_simulation(
    tc: &NativeToolchain, devices: &[DeviceRow], req: &BuildRequest, cancel: &AtomicBool,
) -> Result<SystemSimulation, String> {
    let project = req.design_dir.clone().ok_or("Choose a project directory.")?;
    let s = System::load(&project)?;
    let top = system::top_name(&project)?;
    let (blocks, notes) = (std::cell::RefCell::new(system::Blocks::new()), std::cell::RefCell::new(Vec::new()));
    let options = Options {
        blocks: &|s| {
            let found = system::read_blocks(tc, &project, s, cancel)?;
            blocks.borrow_mut().clone_from(&found);
            Ok(found)
        },
        find: &|| system::find_compiler(req.compiler.as_deref()),
        no_program: false,
        log: &|line| notes.borrow_mut().push(line),
    };
    system::prepare_build(&project, &top, s.board()?.device, &options, cancel).map_err(|e| match e {
        PrepareError::Refused(text) | PrepareError::Failed(text) => text,
        PrepareError::Cancelled => "Cancelled.".into(),
    })?;
    let scope = match &req.scope {
        Some(_) => Some(simulation_source(tc, devices, req, cancel)?),
        None => None,
    };
    if scope.as_ref().is_some_and(|scope| !scope.shared) {
        return Err("On the virtual board, the analyzer must capture on the clock of the system, clk.".into());
    }
    let mut notes = notes.into_inner();
    notes.extend(scope.iter().flat_map(|scope| scope.warnings.clone()));
    let pins = system::pins(&s, &blocks.into_inner())?;
    Ok(SystemSimulation { project, board: s.board, top, pins, scope, notes })
}

/// Checks the generated files and compiles a changed program before a simulation of a system
/// project reads them. Files that were changed by hand are simulated as they are.
pub(super) fn prepare_simulation(tc: &NativeToolchain, req: &mut SimRequest, log: &dyn Fn(String)) -> Result<(), (i32, String)> {
    let Some(project) = req.design_dir.clone().filter(|dir| req.mode == SimMode::Rtl && System::exists(dir)) else { return Ok(()) };
    let refused = |e: String| (EXIT_REFUSED, format!("Error: {e}"));
    let s = System::load(&project).map_err(refused)?;
    let stopped = |e| match e {
        PrepareError::Refused(text) => refused(text),
        PrepareError::Failed(text) => (EXIT_BUILD_FAILED, text),
        PrepareError::Cancelled => (EXIT_CANCELLED, "Cancelled.".into()),
    };
    let top = system::top_name(&project).map_err(refused)?;
    let edited = if tc.synth.is_some() {
        system::check_generated(&project, &top, &s, &|s| system::read_blocks(tc, &project, s, &req.cancel)).map_err(stopped)?
    } else {
        log(format!("Warning: the generated files were not compared with {}, because Yosys is not installed.", system::FILE));
        String::new()
    };
    if !edited.is_empty() {
        log(format!("Warning: these generated files were changed by hand: {edited}"));
    }
    let find = || system::find_compiler(req.compiler.as_deref());
    system::program_to_load(&project, &s, &find, log, &req.cancel).map_err(stopped)?;
    let text = fs::read_to_string(project.join(HEX_FILE)).map_err(|e| refused(format!("Cannot read {HEX_FILE}: {e}")))?;
    match req.files.iter_mut().find(|(name, _)| name == HEX_FILE) {
        Some((_, old)) => *old = text,
        None => req.files.push((HEX_FILE.into(), text)),
    }
    Ok(())
}

/// Puts a program into the folders where the tools look for `firmware.hex`.
pub(super) fn place(hex: &Hex, folders: &[&Path]) -> Result<(), Stop> {
    folders.iter().try_for_each(|dir| hex.write(dir)).map_err(Stop::Refused)
}

/// Lets Yosys read a system that has no program yet, only to look at its signals.
pub(super) fn place_if_missing(project: &Path, folders: &[&Path]) -> Result<(), Stop> {
    if System::exists(project) && !project.join(HEX_FILE).exists() {
        place(&system::idle(&System::load(project).map_err(Stop::Refused)?), folders)?;
    }
    Ok(())
}

/// The block RAMs of the system's own parts in a synthesized design.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SystemRams {
    pub memory_kb: u32,
    pub sizes: &'static [u32],
    pub program: usize,
    pub registers: usize,
    pub keys: usize,
}

impl SystemRams {
    pub fn new(project: &Path) -> Option<Self> {
        let s = System::exists(project).then(|| System::load(project).ok())??;
        Some(Self { memory_kb: s.memory_kb, sizes: System::memory_sizes(&s.board), program: 0, registers: 0, keys: 0 })
    }

    pub fn count(&mut self, cell: &str) {
        let Some((_, part)) = cell.split_once("ff_core.") else { return };
        match part.split('.').next() {
            Some("memory") => self.program += 1,
            Some("cpu") => self.registers += 1,
            Some("keys") => self.keys += 1,
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::super::scope_build::tests::{preset, settings, Project};
    use super::*;
    use crate::core::{EXIT_OK, EXIT_REFUSED};

    fn example(board: &str) -> Project {
        Project::new(&format!("{board} projekt ž"), system::new_project(preset(board), "demo", true).unwrap())
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn example_builds() {
        for board in ["ice40hx8k", "ulx3s"] {
            let p = example(board);
            let (code, report, log) = p.build(None);
            let report = report.expect(&log);
            assert_eq!(code, EXIT_OK, "{log}");
            assert_eq!((report.check_state.as_str(), report.formal_state.as_str()), ("pass", "pass"));
            assert_eq!(report.program.as_deref(), Some("current"));
            let (code, idle, log) = p.build_with(None, |req| req.no_program = true);
            let idle = idle.expect(&log);
            assert_eq!((code, idle.program.as_deref()), (EXIT_OK, Some("none")), "{log}");
            assert_ne!(idle.sha256, report.sha256);
        }
    }

    #[test]
    #[ignore = "requires the native toolchain and a RISC-V compiler"]
    fn simulation_uses_the_new_program() {
        let p = example("ice40hx8k");
        let tc = NativeToolchain::detect(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()).unwrap();
        let compiler = std::env::var_os("FPGAFLOW_RISCV_CC").and_then(|list| std::env::split_paths(&list).next());
        let run_with = |tc: &NativeToolchain, change: (&str, &str)| {
            let main = p.dir.join("firmware/main.c");
            fs::write(&main, fs::read_to_string(&main).unwrap().replace(change.0, change.1)).unwrap();
            let files = fs::read_dir(&p.dir).unwrap().map(|e| e.unwrap().path()).filter(|f| f.is_file())
                .map(|f| (f.file_name().unwrap().to_string_lossy().to_string(), fs::read_to_string(f).unwrap()))
                .filter(|(name, _)| !is_tb_name(name) && (name.ends_with(".v") || name.ends_with(".hex"))).collect();
            let (tx, rx) = std::sync::mpsc::channel();
            let req = SimRequest {
                compiler: compiler.clone(), root: PathBuf::new(), wsl_distro: None, mode: SimMode::Rtl, design_dir: Some(p.dir.clone()), build_dir: None, files,
                custom_tb: Some(p.dir.join("tb_demo.v")), vhdl_top_tb: String::new(), vhdl_stop_time: String::new(),
                cancel: Default::default(), max_seconds: 300,
            };
            run_native_sim(tc, req, tx, || {});
            let (mut log, mut code) = (String::new(), -1);
            for event in rx {
                match event {
                    SimEvent::Log(line) => log += &(line + "\n"),
                    SimEvent::Done(rc, _) => code = rc,
                    _ => {}
                }
            }
            (code, log)
        };
        let run = |change| run_with(&tc, change);
        // Simulators alone are enough.
        let (code, log) = run_with(&NativeToolchain { synth: None, ..tc.clone() }, ("", ""));
        assert!(code == EXIT_OK && log.contains("Fade speed 4") && log.contains("not compared"), "{code} {log}");
        let (code, log) = run(("", ""));
        assert!(code == EXIT_OK && log.contains("Fade speed 4") && !log.contains("Compiling"), "{code} {log}");
        let (code, log) = run(("print(\"Fade speed \")", "print(\"New. Fade speed \")"));
        assert!(code == EXIT_OK && log.contains("New. Fade speed 4") && log.contains("Compiling"), "{code} {log}");
        let (code, log) = run(("int speed = 4;", "int speed = 4"));
        assert!(code == EXIT_BUILD_FAILED && log.contains("firmware/main.c:"), "{code} {log}");

        // New hardware in system.json that was not generated yet.
        let mut s = System::load(&p.dir).unwrap();
        s.add("fan", system::Kind::Pwm { channels: 1, bits: 8 }).unwrap();
        s.save(&p.dir).unwrap();
        let before = fs::read(p.dir.join("firmware/system.h")).unwrap();
        let (code, log) = run(("int speed = 4", "int speed = 4;"));
        assert!(code == EXIT_REFUSED && log.contains("demo.v") && log.contains("fpgaflow system generate"), "{code} {log}");
        assert_eq!(fs::read(p.dir.join("firmware/system.h")).unwrap(), before);
        system::regenerate(&tc, &p.dir, false, &Default::default()).unwrap();
        let (code, log) = run(("", ""));
        assert!(code == EXIT_OK && log.contains("New. Fade speed 4"), "{code} {log}");
        // A testbench that the user changed still runs.
        let bench = p.dir.join("tb_demo.v");
        fs::write(&bench, fs::read_to_string(&bench).unwrap().replace("every expected text appeared", "my own words")).unwrap();
        let (code, log) = run(("", ""));
        assert!(code == EXIT_OK && log.contains("my own words") && log.contains("changed by hand"), "{code} {log}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn old_top_is_refused() {
        let p = example("ice40hx8k");
        fs::write(p.dir.join("demo.v"), "module demo(input wire clk); endmodule\n").unwrap();
        let (code, report, log) = p.build(None);
        assert!(code == EXIT_REFUSED && report.is_none() && log.contains("demo.v"), "{code} {log}");
        let plain = Project::counter("ice40hx8k");
        let (code, _, log) = plain.build_with(None, |req| req.no_program = true);
        assert!(code == EXIT_REFUSED && log.contains("system.json"), "{log}");
    }

    #[test]
    #[ignore = "requires the native toolchain"]
    fn large_capture_is_refused_before_routing() {
        let p = example("ice40hx8k");
        let mut s = System::load(&p.dir).unwrap();
        s.memory_kb = 12;
        s.save(&p.dir).unwrap();
        let tc = NativeToolchain::detect(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()).unwrap();
        system::regenerate(&tc, &p.dir, false, &Default::default()).unwrap();
        let mut capture = settings("ice40hx8k", 4096, &[("ff_cpu_address", 31, 0)]);
        capture.take_uart = true;
        let (code, _, log) = p.build_with(Some(capture), |req| req.no_program = true);
        assert!(code == EXIT_REFUSED && log.contains("24 for 12 KB of program memory") && log.contains("8 KB"), "{log}");
        assert!(!log.contains("Routing"), "{log}");
    }
}
