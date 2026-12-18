// SPDX-License-Identifier: MPL-2.0
//! New system projects, and what a build does before it reads the sources.

use super::{config::*, files::*, firmware::*, generate::*};
use crate::scope::signals::UserPort;
use crate::workspace::{constraints_ext, BoardPreset};
use std::{collections::BTreeMap, path::Path, sync::atomic::AtomicBool};

const EXAMPLE: &str = include_str!("../../../lib/system/example/system.json");
const FADE: &str = include_str!("../../../lib/system/example/fade.v");
const MAIN: &str = include_str!("../../../lib/system/example/main.c");
const EMPTY: &str = include_str!("../../../lib/system/example/empty.c");
const HX8K_HEX: &str = include_str!("../../../lib/system/example/ice40hx8k.hex");
const ULX3S_HEX: &str = include_str!("../../../lib/system/example/ulx3s.hex");

fn example_ports() -> BlockPorts {
    BlockPorts { pins: vec![UserPort { name: "leds".into(), direction: "output".into(), msb: 7, lsb: 0 }], irq: false }
}

/// The files of a new system: the example with its own hardware block and a compiled program, or
/// a system with only a GPIO for the LEDs.
pub fn new_project(board: &BoardPreset, name: &str, example: bool) -> Result<Vec<(String, String)>, String> {
    let mut s = System::new(board)?;
    let mut blocks = Blocks::new();
    let mut files = Vec::new();
    if example {
        let wanted = System::parse(EXAMPLE)?;
        (s.peripherals, s.test) = (wanted.peripherals, wanted.test);
        blocks.insert("fade".into(), example_ports());
        files.push(("fade.v".to_string(), FADE.to_string()));
        files.push((HEX_FILE.into(), if board.id == "ulx3s" { ULX3S_HEX } else { HX8K_HEX }.into()));
    }
    files.push(("firmware/main.c".into(), if example { MAIN } else { EMPTY }.into()));
    files.extend(generate(name, &s, &blocks)?);
    let sources = files.iter().filter(|(name, _)| is_hardware(name))
        .map(|(name, text)| (name.clone(), text.replace('\r', "").into_bytes())).collect::<BTreeMap<_, _>>();
    files.push((ID_FILE.into(), id_file(&s, hash_sources(sources))));
    let ext = constraints_ext(board.flow);
    files.push((format!("{name}.{ext}"), constraint_text(ext, &pin_file_head(board), "", board, &[], &pins(&s, &blocks)?)?));
    files.push((FILE.into(), s.text()?));
    files.push(("design.cfg".into(), format!(
        "# LogicRook project\nDEVICE={}\nPACKAGE={}\nTOP={name}\nFREQ={}\n", board.device, board.package, board.clk_mhz)));
    Ok(files)
}

#[derive(Debug, PartialEq, Eq)]
pub enum PrepareError {
    /// The build does not start.
    Refused(String),
    /// The program has errors.
    Failed(String),
    Cancelled,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Prepared {
    /// What the bitstream holds: `current`, `older source` or `none`.
    pub program: &'static str,
    /// Replaces `firmware.hex` in the build folder.
    pub idle: Option<Hex>,
}

pub struct Options<'a> {
    pub blocks: &'a dyn Fn(&System) -> Result<Blocks, String>,
    pub find: &'a dyn Fn() -> Result<Compiler, String>,
    /// Build with a program that only waits.
    pub no_program: bool,
    pub log: &'a dyn Fn(String),
}

/// Checks the generated files, compiles a changed program if it can, and refreshes `ff_system_id.v`.
pub fn prepare_build(
    project: &Path, top: &str, device: &str, options: &Options, cancel: &AtomicBool,
) -> Result<Prepared, PrepareError> {
    let refused = PrepareError::Refused;
    let s = System::load(project).map_err(refused)?;
    let board = s.board().map_err(refused)?;
    if !device.eq_ignore_ascii_case(board.device) {
        return Err(refused(format!("{FILE} is for the {} with {}, but the project is set to {device}.", board.name, board.device)));
    }
    let files = generate(top, &s, &(options.blocks)(&s).map_err(refused)?).map_err(refused)?;
    let named = |wanted: &[FileState]| state(project, &files).into_iter().filter(|(_, s)| wanted.contains(s))
        .map(|(name, _)| name).collect::<Vec<_>>().join(", ");
    let (edited, old) = (named(&[FileState::Edited]), named(&[FileState::Missing, FileState::Outdated]));
    if !edited.is_empty() {
        return Err(refused(format!("These generated files were changed by hand: {edited}. Copy your changes elsewhere, then run \
            fpgaflow system generate --replace-edited, or use Generate on the System page.")));
    }
    if !old.is_empty() {
        return Err(refused(format!("These generated files do not match {FILE}: {old}. \
            Run fpgaflow system generate, or use Generate on the System page.")));
    }
    let prepared = if options.no_program {
        (options.log)("The bitstream gets a program that only waits.".into());
        Prepared { program: "none", idle: Some(idle(&s)) }
    } else {
        Prepared { program: prepare_program(project, &s, options.find, options.log, cancel, WITHOUT)?, idle: None }
    };
    refresh_id(project, &s).map_err(refused)?;
    Ok(prepared)
}

const WITHOUT: &str = "\nOr build without a program (--no-program) and load one later.";

/// The program to load, by the rules of a build.
pub fn program_to_load(
    project: &Path, s: &System, find: &dyn Fn() -> Result<Compiler, String>, log: &dyn Fn(String), cancel: &AtomicBool,
) -> Result<Hex, PrepareError> {
    prepare_program(project, s, find, log, cancel, "")?;
    Hex::read(project).and_then(|hex| hex.ok_or_else(|| format!("{HEX_FILE} is missing."))).map_err(PrepareError::Refused)
}

/// Compiles a changed program if it can. `otherwise` tells what else one can do without a compiler.
fn prepare_program(
    project: &Path, s: &System, find: &dyn Fn() -> Result<Compiler, String>, log: &dyn Fn(String), cancel: &AtomicBool, otherwise: &str,
) -> Result<&'static str, PrepareError> {
    let refused = PrepareError::Refused;
    let state = program_state(project, s);
    if state == Ok(ProgramState::Current) {
        return Ok("current");
    }
    let compiler = match find() {
        Ok(compiler) => compiler,
        Err(install) if state == Ok(ProgramState::SourceNewer) => {
            log(format!("Warning: this uses the older program in {HEX_FILE}, because the C source changed and cannot be compiled.\n{install}"));
            return Ok("older source");
        }
        Err(install) => {
            let why = match state {
                Ok(ProgramState::OtherSystem) => format!("The program in {HEX_FILE} was compiled for another version of this system."),
                Ok(_) => format!("There is no compiled program {HEX_FILE}."),
                Err(e) => e,
            };
            return Err(refused(format!("{why}\n{install}{otherwise}")));
        }
    };
    log(format!("Compiling the program: {}", compiler.version));
    let (hex, warnings) = compile(project, s, &compiler, cancel).map_err(|e| match e {
        CompileError::Cancelled => PrepareError::Cancelled,
        CompileError::Failed(_) | CompileError::TooLarge { .. } => PrepareError::Failed(e.to_string()),
        CompileError::NoCompiler(text) | CompileError::Other(text) => refused(text),
    })?;
    for warning in warnings {
        log(warning.to_string());
    }
    log(format!("The program uses {} of {} bytes.", hex.program.data_end, s.memory_kb * 1024));
    if let Some(text) = hex.program.stack_warning(s.memory_kb) {
        log(format!("Warning: {text}"));
    }
    hex.write(project).map_err(refused)?;
    Ok("current")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::{run_proc, NativeToolchain};
    use crate::workspace::BOARD_PRESETS;
    use std::{fs, path::PathBuf};

    pub(super) struct Project(pub PathBuf);

    impl Drop for Project {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn preset(id: &str) -> &'static BoardPreset {
        BOARD_PRESETS.iter().find(|b| b.id == id).unwrap()
    }

    /// A new project in a folder with a space and a letter that is not ASCII.
    fn create(board: &str, example: bool) -> Project {
        let base = crate::engine::new_run_dir("unittest").unwrap();
        let p = Project(base.join("my projekt ž"));
        fs::create_dir_all(p.0.join("firmware")).unwrap();
        for (name, text) in new_project(preset(board), "demo", example).unwrap() {
            fs::write(p.0.join(name), text).unwrap();
        }
        p
    }

    fn fade_ports() -> Blocks {
        Blocks::from([("fade".into(), example_ports())])
    }

    #[test]
    fn example_is_complete() {
        for board in ["ice40hx8k", "ulx3s"] {
            let p = create(board, true);
            let s = System::load(&p.0).unwrap();
            let files = generate("demo", &s, &fade_ports()).unwrap();
            assert!(state(&p.0, &files).iter().all(|(_, state)| *state == FileState::Current));
            assert_eq!(program_state(&p.0, &s).unwrap(), ProgramState::Current, "{board}");
            // Nothing is left to write: pins and the hardware hash are right too.
            assert_eq!(regenerate_with(&p.0, &s, &fade_ports(), false).unwrap(), Vec::<String>::new());
            let id = fs::read_to_string(p.0.join(ID_FILE)).unwrap();
            refresh_id(&p.0, &s).unwrap();
            assert_eq!(fs::read_to_string(p.0.join(ID_FILE)).unwrap(), id);
            let pins = fs::read_to_string(p.0.join(format!("demo.{}", if board == "ulx3s" { "lpf" } else { "pcf" }))).unwrap();
            assert!(pins.contains("fade_leds[7]") && pins.contains("uart_rx"), "{pins}");

            let p = create(board, false);
            let s = System::load(&p.0).unwrap();
            assert_eq!(regenerate_with(&p.0, &s, &Blocks::new(), false).unwrap(), Vec::<String>::new());
            assert_eq!(program_state(&p.0, &s).unwrap(), ProgramState::Missing);
            assert!(!p.0.join("fade.v").exists());
        }
        assert!(new_project(preset("icestick"), "demo", true).unwrap_err().contains("HX8K"));
        assert!(new_project(preset("ulx3s"), "fade", true).unwrap_err().contains("fade"));
    }

    /// What a build does, with or without a compiler. The compiler does not exist, so an attempt
    /// to use it is an error that names it.
    fn build(p: &Project, compiler: bool, no_program: bool) -> (Result<Prepared, PrepareError>, String) {
        let find = || match compiler {
            true => Ok(Compiler { path: "fake-clang".into(), kind: CompilerKind::Gcc, version: "fake".into() }),
            false => Err("Install something.".to_string()),
        };
        let log = std::cell::RefCell::new(String::new());
        let options = Options { blocks: &|_| Ok(fade_ports()), find: &find, no_program, log: &|l| *log.borrow_mut() += &l };
        let done = prepare_build(&p.0, "demo", "iCE40HX8K", &options, &AtomicBool::new(false));
        (done, log.into_inner())
    }

    fn refused(result: Result<Prepared, PrepareError>) -> String {
        match result {
            Err(PrepareError::Refused(text)) => text,
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn build_rules() {
        let p = create("ice40hx8k", true);
        let hex = || fs::read_to_string(p.0.join(HEX_FILE)).unwrap();
        for compiler in [true, false] {
            let (done, log) = build(&p, compiler, false);
            assert_eq!((done.unwrap(), log.as_str()), (Prepared { program: "current", idle: None }, ""));
        }
        let original = hex();
        let at = original.find("interface ").unwrap() + "interface ".len();
        let digit = if original[at..].starts_with('0') { "1" } else { "0" };
        let other_system = original[..at].to_string() + digit + &original[at + 1..];

        // Newer source: compile, or go on with the older program and say so.
        let main = p.0.join("firmware/main.c");
        fs::write(&main, fs::read_to_string(&main).unwrap() + "// new\n").unwrap();
        assert!(refused(build(&p, true, false).0).contains("fake-clang"));
        let (done, log) = build(&p, false, false);
        assert_eq!(done.unwrap(), Prepared { program: "older source", idle: None });
        assert!(log.contains("older") && log.contains("Install something."), "{log}");

        // No program, or one for another system: compile or refuse.
        for other in [None, Some(other_system.clone()), Some(original.replacen("bytes ", "bytes 4", 1))] {
            match &other {
                Some(text) => fs::write(p.0.join(HEX_FILE), text).unwrap(),
                None => fs::remove_file(p.0.join(HEX_FILE)).unwrap(),
            }
            assert!(refused(build(&p, true, false).0).contains("fake-clang"));
            let text = refused(build(&p, false, false).0);
            assert!(text.contains("--no-program") && text.contains("Install something."), "{text}");
            // Without a program nothing is compiled, and the file stays as it is.
            let (done, _) = build(&p, false, true);
            let done = done.unwrap();
            assert_eq!((done.program, done.idle), ("none", Some(idle(&System::load(&p.0).unwrap()))));
            assert_eq!(fs::read_to_string(p.0.join(HEX_FILE)).ok(), other);
        }
        fs::write(p.0.join(HEX_FILE), &original).unwrap();

        // Hardware sources count in the id file.
        let id = || fs::read_to_string(p.0.join(ID_FILE)).unwrap();
        let before = id();
        let fade = fs::read_to_string(p.0.join("fade.v")).unwrap();
        fs::write(p.0.join("fade.v"), format!("{fade}// slower\n")).unwrap();
        build(&p, false, false).0.unwrap();
        assert_ne!(id(), before);

        // A top module that does not match system.json is refused, changed or only old.
        let top = fs::read_to_string(p.0.join("demo.v")).unwrap();
        fs::write(p.0.join("demo.v"), format!("{top}// mine\n")).unwrap();
        let text = refused(build(&p, false, false).0);
        assert!(text.contains("demo.v") && text.contains("by hand") && text.contains("fpgaflow system generate"), "{text}");
        fs::write(p.0.join("demo.v"), &top).unwrap();
        let mut s = System::load(&p.0).unwrap();
        s.add("fan", Kind::Pwm { channels: 1, bits: 8 }).unwrap();
        s.save(&p.0).unwrap();
        let text = refused(build(&p, false, false).0);
        assert!(text.contains("demo.v") && text.contains("ff_system_pwm.v") && text.contains("fpgaflow system generate"), "{text}");

        // The device of the project must be the system's board.
        let options = Options { blocks: &|_| Ok(fade_ports()), find: &|| Err(String::new()), no_program: false, log: &|_| {} };
        let text = refused(prepare_build(&p.0, "demo", "ECP5-45F", &options, &AtomicBool::new(false)));
        assert!(text.contains("iCE40HX8K") && text.contains("ECP5-45F"), "{text}");
    }

    fn toolchain() -> NativeToolchain {
        NativeToolchain::detect(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()).unwrap()
    }

    /// The compilers named in FPGAFLOW_RISCV_CC, or the one that Studio finds.
    fn compilers() -> Vec<Compiler> {
        match std::env::var_os("FPGAFLOW_RISCV_CC") {
            Some(list) => std::env::split_paths(&list).map(|p| find_compiler(Some(&p)).unwrap()).collect(),
            None => vec![find_compiler(None).unwrap()],
        }
    }

    #[test]
    #[ignore = "needs Yosys"]
    fn example_ports_are_known() {
        let p = create("ice40hx8k", true);
        let s = System::load(&p.0).unwrap();
        assert_eq!(read_blocks(&toolchain(), &p.0, &s, &AtomicBool::new(false)).unwrap(), fade_ports());
    }

    /// Runs the generated testbench and returns its exit code and output.
    fn simulate(p: &Project) -> (i32, String) {
        let tc = toolchain();
        let mut c = tc.cmd(tc.iverilog.as_ref().unwrap());
        c.current_dir(&p.0).args(["-g2012", "-o", "sim.vvp"]);
        let mut names = fs::read_dir(&p.0).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect::<Vec<_>>();
        names.sort();
        c.args(names.iter().filter(|n| n.ends_with(".v")));
        let out = run_proc(c, None, None, &mut |_| {});
        assert_eq!(out.code(), Some(0), "{}", out.output);
        let mut c = tc.cmd(tc.vvp.as_ref().unwrap());
        c.current_dir(&p.0).args(["-n", "sim.vvp"]);
        let out = run_proc(c, None, None, &mut |_| {});
        (out.code().unwrap(), out.output)
    }

    #[test]
    #[ignore = "needs Icarus Verilog and a RISC-V compiler"]
    fn example_testbench_passes() {
        for board in ["ice40hx8k", "ulx3s"] {
            let p = create(board, true);
            let (code, out) = simulate(&p);
            assert!(code == 0 && out.contains("PASS: every expected text appeared"), "{out}");
            assert!(out.contains("Fade speed 4. Press + or - to change it.") && out.contains("Fade speed 5"), "{out}");
            let mut s = System::load(&p.0).unwrap();
            for c in compilers() {
                let (hex, warnings) = compile(&p.0, &s, &c, &AtomicBool::new(false)).unwrap();
                assert!(warnings.is_empty(), "{warnings:?}");
                hex.write(&p.0).unwrap();
                let (code, out) = simulate(&p);
                assert!(code == 0 && out.contains("PASS: every expected text appeared"), "{}: {out}", c.version);
            }
            *s.test.last_mut().unwrap() = TestStep::Expect("Fade speed 6".into());
            s.save(&p.0).unwrap();
            regenerate_with(&p.0, &s, &fade_ports(), false).unwrap();
            // The limit is for a whole program. This one only has to miss its text.
            let bench = p.0.join("tb_demo.v");
            fs::write(&bench, fs::read_to_string(&bench).unwrap().replace("LIMIT=5000000", "LIMIT=100000")).unwrap();
            let (code, out) = simulate(&p);
            assert!(code != 0 && out.contains("FAIL: waited for \"Fade speed 6\""), "{out}");
        }
    }

    /// Run with FPGAFLOW_WRITE_EXAMPLE=1 to update the files in lib/system/example.
    #[test]
    #[ignore = "needs clang for RISC-V"]
    fn example_program_is_fresh() {
        for (board, stored) in [("ice40hx8k", HX8K_HEX), ("ulx3s", ULX3S_HEX)] {
            let p = create(board, true);
            let s = System::load(&p.0).unwrap();
            let clang = compilers().into_iter().find(|c| c.kind != CompilerKind::Gcc).expect("clang");
            compile(&p.0, &s, &clang, &AtomicBool::new(false)).unwrap().0.write(&p.0).unwrap();
            let fresh = fs::read_to_string(p.0.join(HEX_FILE)).unwrap();
            if std::env::var_os("FPGAFLOW_WRITE_EXAMPLE").is_some() {
                let file = Path::new(env!("CARGO_MANIFEST_DIR")).join(format!("../lib/system/example/{board}.hex"));
                fs::write(file, &fresh).unwrap();
            } else {
                assert!(fresh == stored.replace("\r\n", "\n"), "{board}: run this test with FPGAFLOW_WRITE_EXAMPLE=1");
            }
        }
    }
}
