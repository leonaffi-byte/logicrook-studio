// SPDX-License-Identifier: MPL-2.0
use super::*;
use engine::synthesis;

pub(super) const HELP: &str = "\
Usage: fpgaflow synth <design-dir | files...> [--device MODEL] [--top TOP] [-o DIR]

Map Verilog, SystemVerilog or VHDL to a technology netlist with Yosys.
A project supplies DEVICE, TOP and SRCS from design.cfg unless overridden.
Pass a model or listed alias. Run fpgaflow devices --family synth
for additional families. Package and pin constraints do not apply here.

Outputs in a fresh run directory or a new or empty -o/--out directory:
  synth.json       mapped Yosys netlist
  synthesis.json   device, mapper, top-level cell counts and limits
  synth.log        tool output

Exit 0 means mapping and structural checks passed. This command does not
place, route, time, program, or prove the design.
";

pub(super) fn run(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{HELP}");
        return EXIT_OK;
    }
    let a = parse_args(
        rest,
        &["--device", "--top", "--out"],
        &[],
        &[("-o", "--out")],
    )
    .unwrap_or_else(|e| usage_error("synth", &e));
    if a.positional.is_empty() {
        usage_error("synth", "give a project directory or source files");
    }
    let root = repo_root();
    let mut req = BuildRequest {
        device: a.value("--device").unwrap_or_default().to_owned(),
        top: a.value("--top").unwrap_or_default().to_owned(),
        ..Default::default()
    };
    if a.positional.len() == 1 && Path::new(&a.positional[0]).is_dir() {
        req.design_dir = Some(PathBuf::from(&a.positional[0]));
    } else {
        if req.device.is_empty() {
            usage_error("synth", "specify --device with source files");
        }
        let mut seen = std::collections::HashSet::new();
        for name in &a.positional {
            let path = Path::new(name);
            let ext = path
                .extension()
                .unwrap_or_default()
                .to_string_lossy()
                .to_ascii_lowercase();
            if !matches!(
                ext.as_str(),
                "v" | "sv" | "vh" | "svh" | "inc" | "vhd" | "vhdl"
            ) {
                usage_error(
                    "synth",
                    &format!("expected an HDL file or header, got '{name}'"),
                );
            }
            let file = read_named(path);
            if !seen.insert(file.0.to_ascii_lowercase()) {
                usage_error("synth", &format!("duplicate source name '{}'", file.0));
            }
            req.custom_files.push(file);
        }
    }
    let rows = devices(&root);
    let report = synthesis::run(&toolchain(&root), &rows, &req, &AtomicBool::new(false))
        .unwrap_or_else(|synthesis::Error(code, msg)| die(code, &msg));
    let dir = if let Some(out) = a.value("--out") {
        let dir = Path::new(out);
        report.export(dir).unwrap_or_else(|e| {
            die(
                core::EXIT_BUILD_FAILED,
                &format!("Cannot export to {out}: {e}"),
            )
        });
        dir
    } else {
        &report.dir
    };
    println!(
        "{} ({})  {}  {:.2} s",
        report.device, report.family, report.mapper, report.elapsed_s
    );
    println!(
        "Top {}  {} cells",
        report.top,
        report.top_cells.values().sum::<usize>()
    );
    for (name, count) in &report.top_cells {
        println!("  {name:<26} {count}");
    }
    println!(
        "Netlist  {}\n{}",
        dir.join("synth.json").display(),
        report.limits
    );
    if !report.notes.is_empty() {
        println!("Notes");
        for note in &report.notes {
            println!("  - {note}");
        }
    }
    EXIT_OK
}
