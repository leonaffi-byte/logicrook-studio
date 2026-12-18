// SPDX-License-Identifier: MPL-2.0
//! `fpgaflow system`: generate the hardware of a system, compile its program, load it.

use super::{die, parse_args, repo_root, toolchain, usage_error, wants_help, Args};
use fpgaflow_studio::core::{EXIT_OK, EXIT_REFUSED};
use fpgaflow_studio::system::{self, GenerateError, Kind, System};
use std::{path::PathBuf, sync::atomic::AtomicBool};

pub const HELP: &str = "\
Usage: fpgaflow system generate PROJECT [--replace-edited]

A system is a small RISC-V computer described by system.json in the project folder, for the
HX8K Breakout and the ULX3S. It has not been tested on a physical board.

generate  writes the Verilog, testbench, C header and linker script, and adds the board's
          pins to the constraint file. A generated file that you changed is kept, and nothing
          is written, unless --replace-edited is given.

Exit status: 0 done; 2 refused.
";

pub fn run(args: &[String]) -> i32 {
    if wants_help(args) {
        print!("{HELP}");
        return EXIT_OK;
    }
    match args.split_first().map(|(command, rest)| (command.as_str(), rest)) {
        Some(("generate", rest)) => generate(rest),
        _ => usage("use generate"),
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
