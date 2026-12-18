// SPDX-License-Identifier: MPL-2.0
//! New system projects, and what a build does before it reads the sources.

use super::{config::*, files::*, firmware::*, generate::*};
use crate::scope::signals::UserPort;
use crate::workspace::{constraints_ext, BoardPreset, BOARD_PRESETS};
use std::{collections::BTreeMap, fs, path::Path, sync::atomic::AtomicBool};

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

/// The modules and entities in the project's hardware sources.
fn declared(project: &Path) -> Vec<String> {
    let mut names = Vec::new();
    for path in fs::read_dir(project).into_iter().flatten().flatten().map(|e| e.path()) {
        let name = path.file_name().unwrap_or_default().to_string_lossy().to_ascii_lowercase();
        let Ok(text) = fs::read_to_string(&path) else { continue };
        if crate::engine::is_tb_name(&name) {
            continue;
        }
        if name.ends_with(".v") || name.ends_with(".sv") {
            names.extend(crate::editor::parse_verilog_modules(&text).into_iter().map(|m| m.name));
        } else if name.ends_with(".vhd") || name.ends_with(".vhdl") {
            names.extend(crate::editor::parse_vhdl_entities(&text).into_iter().map(|e| e.name));
        }
    }
    names
}

/// Adds a system with a GPIO for the LEDs to a project that has no top module yet. Keeps every
/// file of the user and writes nothing if it cannot.
pub fn add_to_project(project: &Path, name: &str, device: &str, package: &str) -> Result<System, String> {
    if System::exists(project) {
        return Err(format!("This project has a {FILE} already."));
    }
    let board = BOARD_PRESETS.iter().find(|b| {
        !System::memory_sizes(b.id).is_empty() && b.device.eq_ignore_ascii_case(device) && b.package.eq_ignore_ascii_case(package)
    }).ok_or_else(|| format!("The System builder supports the HX8K Breakout (iCE40HX8K, ct256) and the ULX3S (ECP5-85F, \
        caBGA381) in this version. This project is for {device}, {package}."))?;
    let cfg_path = project.join("design.cfg");
    let cfg = fs::read_to_string(&cfg_path).unwrap_or_default();
    let keys = crate::core::parse_cfg_text(&cfg);
    let given = keys.get("TOP").filter(|top| !top.is_empty());
    let modules = declared(project);
    if let Some(top) = modules.iter().find(|m| given.is_none_or(|top| top == *m)) {
        return Err(format!("This project already has the top module {top}, and a system brings its own. Create a new project \
            with New project > System, and add your modules to it as blocks."));
    }
    let top = given.cloned().unwrap_or_else(|| crate::workspace::sanitize_ident(name));
    let s = System::new(board)?;
    let files = generate(&top, &s, &Blocks::new())?;
    if let Some((file, _)) = state(project, &files).into_iter().find(|(_, state)| *state == FileState::Edited) {
        return Err(format!("The system needs the name {file} for a generated file. Rename your file first."));
    }
    let mut text = cfg;
    let mut add = |key: &str, value: &str| {
        if keys.get(key).is_none_or(|v| v.is_empty()) {
            if !text.is_empty() && !text.ends_with('\n') {
                text.push('\n');
            }
            text += &format!("{key}={value}\n");
        }
    };
    add("DEVICE", board.device);
    add("TOP", &top);
    add("FREQ", &board.clk_mhz.to_string());
    let main = project.join("firmware/main.c");
    if !main.exists() {
        replace(&main, EMPTY)?;
    }
    replace(&cfg_path, &text)?;
    s.save(project)?;
    regenerate_with(project, &s, &Blocks::new(), false).map_err(|e| e.to_string())?;
    Ok(s)
}

/// What a bitstream holds, to compare with the project later.
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Image {
    /// `System::interface_hash`.
    pub interface: [u8; 8],
    /// `source_hash` of the hardware.
    pub sources: [u8; 8],
    /// `firmware_hash` of the program, or None for one that only waits.
    pub program: Option<[u8; 8]>,
}

impl Image {
    /// For a project that is ready to build.
    pub fn new(project: &Path, no_program: bool) -> Result<Self, String> {
        let program = if no_program { None } else { Hex::read(project)?.map(|hex| hex.sources) };
        Ok(Self { interface: System::load(project)?.interface_hash(), sources: source_hash(project)?, program })
    }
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

/// Refuses files that were generated from another description. Returns the names of those that were
/// changed by hand.
pub fn check_generated(
    project: &Path, top: &str, s: &System, blocks: &dyn Fn(&System) -> Result<Blocks, String>,
) -> Result<String, PrepareError> {
    let files = blocks(s).and_then(|blocks| generate(top, s, &blocks)).map_err(PrepareError::Refused)?;
    let states = state(project, &files);
    let named = |wanted: &[FileState]| states.iter().filter(|(_, s)| wanted.contains(s))
        .map(|(name, _)| name.as_str()).collect::<Vec<_>>().join(", ");
    let old = named(&[FileState::Missing, FileState::Outdated]);
    if !old.is_empty() {
        return Err(PrepareError::Refused(format!("These generated files do not match {FILE}: {old}. \
            Run fpgaflow system generate, or use Generate on the System page.")));
    }
    Ok(named(&[FileState::Edited]))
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
    let edited = check_generated(project, top, &s, options.blocks)?;
    if !edited.is_empty() {
        return Err(refused(format!("These generated files were changed by hand: {edited}. Copy your changes elsewhere, then run \
            fpgaflow system generate --replace-edited, or use Generate on the System page.")));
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
    use std::path::PathBuf;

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
        let base = crate::engine::test_dir().unwrap();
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

    #[test]
    fn existing_project_gets_a_system() {
        let p = Project(crate::engine::test_dir().unwrap());
        let write = |name: &str, text: &str| fs::write(p.0.join(name), text).unwrap();
        let read = |name: &str| fs::read_to_string(p.0.join(name)).unwrap();
        let files = || fs::read_dir(&p.0).unwrap().count();
        let add = || add_to_project(&p.0, "my lab", "iCE40HX8K", "ct256");
        // A top module that exists is never replaced.
        write("design.cfg", "# mine\nDEVICE=iCE40HX8K\nTOP=blinky\n");
        write("lamp.v", "// the lamp\nmodule\n  blinky (input wire clk); endmodule\n");
        assert!(add().unwrap_err().contains("blinky"));
        write("design.cfg", "# mine\nDEVICE=iCE40HX8K\n");
        assert!(add().unwrap_err().contains("blinky"));
        // Nor is a file that has the name of a generated one.
        write("design.cfg", "# mine\nDEVICE=iCE40HX8K\nTOP=lamp\n");
        assert!(add().unwrap_err().contains("lamp.v"));
        assert!(add_to_project(&p.0, "my lab", "iCE40HX8K", "cb132").unwrap_err().contains("HX8K Breakout"));
        assert!(add_to_project(&p.0, "my lab", "iCE40UP5K", "sg48").unwrap_err().contains("HX8K Breakout"));
        assert_eq!(files(), 2);

        write("design.cfg", "# mine\nDEVICE=iCE40HX8K");
        write("lamp.v", "// module blinky\n");
        write("pins.pcf", "# my pins\n");
        let s = add().unwrap();
        assert_eq!((System::load(&p.0).unwrap(), s.peripherals[0].name.as_str()), (s.clone(), "leds"));
        assert_eq!(read("design.cfg"), "# mine\nDEVICE=iCE40HX8K\nTOP=my_lab\nFREQ=12\n");
        assert!(read("pins.pcf").starts_with("# my pins\n") && read("pins.pcf").contains("leds_out[0]"));
        assert!(read("firmware/main.c").contains("main") && read("my_lab.v").contains("module my_lab"));
        assert_eq!(regenerate_with(&p.0, &s, &Blocks::new(), false).unwrap(), Vec::<String>::new());
        assert!(add().unwrap_err().contains("system.json"));
    }

    #[test]
    fn image_tells_what_a_build_holds() {
        let p = create("ice40hx8k", true);
        let s = System::load(&p.0).unwrap();
        let image = Image::new(&p.0, false).unwrap();
        assert_eq!(image, Image { interface: s.interface_hash(), sources: source_hash(&p.0).unwrap(), program: Some(firmware_hash(&p.0).unwrap()) });
        assert_eq!(Image::new(&p.0, true).unwrap().program, None);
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
