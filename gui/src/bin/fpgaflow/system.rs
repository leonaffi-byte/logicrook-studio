// SPDX-License-Identifier: MPL-2.0
//! `fpgaflow system`: generate the hardware of a system, compile its program, load it.

use super::{die, parse_args, parse_num, repo_root, toolchain, usage_error, wants_help, Args};
use fpgaflow_studio::core::{EXIT_BUILD_FAILED, EXIT_CANCELLED, EXIT_FAILED, EXIT_OK, EXIT_REFUSED};
use fpgaflow_studio::scope::client;
use fpgaflow_studio::system::{self, CompileError, GenerateError, Hex, Kind, PrepareError, RunState, System, SystemEvent};
use fpgaflow_studio::workspace::{write_files, BOARD_PRESETS};
use std::io::{BufRead, Write};
use std::{fs, path::{Path, PathBuf}, sync::{atomic::AtomicBool, mpsc}, time::Duration};

pub const HELP: &str = "\
Usage: fpgaflow system new BOARD DIRECTORY [--empty]
       fpgaflow system generate PROJECT [--replace-edited]
       fpgaflow system compile PROJECT [--cc PATH]
       fpgaflow system load PROJECT --port NAME [--console] [--timeout SECONDS] [--cc PATH]
       fpgaflow system console PROJECT --port NAME [--timeout SECONDS]

A system is a small RISC-V computer described by system.json in the project folder, for the
HX8K Breakout and the ULX3S. It has not been tested on a physical board.

new       creates a project for ice40hx8k or ulx3s: an example with its own hardware block and
          a compiled C program, or with --empty only a GPIO for the LEDs.
generate  writes the Verilog, testbench, C header and linker script, and adds the board's
          pins to the constraint file. A generated file that you changed is kept, and nothing
          is written, unless --replace-edited is given.
compile   compiles every .c and .S file in firmware/ and writes firmware.hex. It uses clang
          with lld, or GCC for RISC-V: the first one found, or the one at PATH.
load      compiles a changed program and loads it into a board that runs this system. The FPGA
          does not need to be built or programmed again. With --console it stays open, like
          console, until the program ends. 'fpgaflow scope ports' lists the ports.
console   shows what the program prints, and sends each line that you type.

--timeout limits how long the console stays open. Without it there is no limit.

Exit status: 0 done, or the program ended with code 0; 1 it ended with another code, stopped at
an error, did not end in time, or the board failed; 2 refused, or no compiler; 4 the program has
errors; 130 cancelled.
";

pub fn run(args: &[String]) -> i32 {
    if wants_help(args) {
        print!("{HELP}");
        return EXIT_OK;
    }
    match args.split_first().map(|(command, rest)| (command.as_str(), rest)) {
        Some(("new", rest)) => new(rest),
        Some(("generate", rest)) => generate(rest),
        Some(("compile", rest)) => compile(rest),
        Some(("load", rest)) => connect(rest, true),
        Some(("console", rest)) => connect(rest, false),
        _ => usage("use new, generate, compile, load or console"),
    }
}

fn usage(text: &str) -> ! {
    usage_error("system", text)
}

fn project(a: &Args) -> PathBuf {
    match &a.positional[..] {
        [dir] => PathBuf::from(dir),
        _ => usage("give one project directory"),
    }
}

fn new(args: &[String]) -> i32 {
    let a = parse_args(args, &[], &["--empty"], &[]).unwrap_or_else(|e| usage(&e));
    let [board, dir] = &a.positional[..] else { usage("give a board and a new directory") };
    let preset = BOARD_PRESETS.iter().find(|b| b.id.eq_ignore_ascii_case(board))
        .unwrap_or_else(|| usage(&format!("unknown board {board}, see fpgaflow boards")));
    let files = system::new_project(preset, "demo", !a.flag("--empty")).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
    let dir = Path::new(dir);
    fs::create_dir(dir).unwrap_or_else(|e| die(EXIT_REFUSED, &format!("Cannot create {}: {e}", dir.display())));
    write_files(dir, &files).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
    println!("Created {} for {}. The system builder has not been tested on a physical board.", dir.display(), preset.name);
    EXIT_OK
}

fn generate(args: &[String]) -> i32 {
    let a = parse_args(args, &[], &["--replace-edited"], &[]).unwrap_or_else(|e| usage(&e));
    let project = project(&a);
    let refuse = |e: GenerateError| -> ! {
        let hint = if matches!(e, GenerateError::Edited(_)) { " Copy your changes elsewhere, then use --replace-edited." } else { "" };
        die(EXIT_REFUSED, &format!("{e}{hint}"))
    };
    let s = System::load(&project).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
    // Only a custom block needs Yosys, to read its ports.
    let custom = s.peripherals.iter().any(|p| matches!(p.kind, Kind::Custom { .. }));
    let blocks = if custom {
        let tc = toolchain(&repo_root());
        system::read_blocks(&tc, &project, &s, &AtomicBool::new(false)).unwrap_or_else(|e| die(EXIT_REFUSED, &e))
    } else {
        Default::default()
    };
    let written = system::regenerate_with(&project, &s, &blocks, a.flag("--replace-edited")).unwrap_or_else(|e| refuse(e));
    if written.is_empty() {
        println!("The generated files are up to date.");
    }
    for name in written {
        println!("Wrote {name}");
    }
    EXIT_OK
}

fn compile(args: &[String]) -> i32 {
    let a = parse_args(args, &["--cc"], &[], &[]).unwrap_or_else(|e| usage(&e));
    let project = project(&a);
    let refuse = |e: String| -> ! { die(EXIT_REFUSED, &e) };
    let s = System::load(&project).unwrap_or_else(|e| refuse(e));
    let compiler = system::find_compiler(a.value("--cc").map(Path::new)).unwrap_or_else(|e| refuse(e));
    println!("{}", compiler.version);
    let (hex, warnings) = match system::compile(&project, &s, &compiler, &AtomicBool::new(false)) {
        Ok(done) => done,
        Err(e @ (CompileError::Failed(_) | CompileError::TooLarge { .. })) => {
            eprintln!("{e}");
            return EXIT_BUILD_FAILED;
        }
        Err(e) => refuse(e.to_string()),
    };
    for warning in warnings {
        eprintln!("{warning}");
    }
    let memory = s.memory_kb * 1024;
    println!("The program uses {} of {memory} bytes.", hex.program.data_end);
    if let Some(text) = hex.program.stack_warning(s.memory_kb) {
        eprintln!("warning: {text}");
    }
    hex.write(&project).unwrap_or_else(|e| refuse(e));
    println!("Wrote {}", system::HEX_FILE);
    EXIT_OK
}

fn connect(args: &[String], load: bool) -> i32 {
    let (valued, switches): (&[_], &[_]) = if load { (&["--port", "--timeout", "--cc"], &["--console"]) } else { (&["--port", "--timeout"], &[]) };
    let a = parse_args(args, valued, switches, &[]).unwrap_or_else(|e| usage(&e));
    let project = project(&a);
    let Some(port) = a.value("--port") else { usage("choose the board's port with --port. 'fpgaflow scope ports' lists them") };
    let console = !load || a.flag("--console");
    let seconds: Option<f64> = parse_num(&a, "--timeout").unwrap_or_else(|e| usage(&e));
    if seconds.is_some_and(|s| !(s > 0.0 && s <= 1e6)) {
        usage("--timeout must be a positive number of seconds");
    }
    if seconds.is_some() && !console {
        usage("--timeout needs --console");
    }
    let s = System::load(&project).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
    let hex = load.then(|| program(&project, &s, a.value("--cc").map(Path::new)));
    #[cfg(windows)]
    super::exit_on_ctrl_c();
    let link = client::SerialLink::open(port).unwrap_or_else(|e| die(EXIT_FAILED, &e));
    let (typed, keys) = mpsc::channel();
    if console {
        std::thread::spawn(move || {
            let mut input = std::io::stdin().lock();
            let mut line = Vec::new();
            while input.read_until(b'\n', &mut line).is_ok_and(|n| n > 0) && typed.send(std::mem::take(&mut line)).is_ok() {}
        });
    }
    let tell = |event| match event {
        SystemEvent::Connected(b) => eprintln!("Connected to a system with {} KB of memory at {} MHz.", b.memory_kb, b.clock_hz as f64 / 1e6),
        SystemEvent::Loading { sent, total } if sent == total => eprintln!("Loaded {total} bytes."),
        SystemEvent::Text(text) => {
            let mut out = std::io::stdout();
            if out.write_all(&text).and_then(|_| out.flush()).is_err() {
                // The reader of a pipe has closed it.
                std::process::exit(EXIT_FAILED);
            }
        }
        SystemEvent::Warning(text) => eprintln!("warning: {text}"),
        // The states and errors that matter are in the result.
        _ => {}
    };
    let mut board = client::Client::new(link, client::SERIAL_REPLY);
    match system::converse(&mut board, &project, hex, console, seconds.map(Duration::from_secs_f64), &keys, &tell) {
        Ok(state) => {
            eprintln!("{state}");
            let good = state == RunState::Exited(0) || state == RunState::Running && !console;
            if good { EXIT_OK } else { EXIT_FAILED }
        }
        Err(e) => die(if e == system::BUILD_FIRST { EXIT_REFUSED } else { EXIT_FAILED }, &e),
    }
}

/// The program to load, compiled first if its source changed.
fn program(project: &Path, s: &System, cc: Option<&Path>) -> Hex {
    let find = || system::find_compiler(cc);
    system::program_to_load(project, s, &find, &|line| eprintln!("{line}"), &AtomicBool::new(false)).unwrap_or_else(|e| match e {
        PrepareError::Refused(text) => die(EXIT_REFUSED, &text),
        PrepareError::Failed(text) => die(EXIT_BUILD_FAILED, &text),
        PrepareError::Cancelled => std::process::exit(EXIT_CANCELLED),
    })
}
