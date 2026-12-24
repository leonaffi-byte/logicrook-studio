// SPDX-License-Identifier: MPL-2.0
use super::*;
use engine::vendor::{self, Backend, Request};

pub(super) const HELP: &str = "\
Usage: fpgaflow bitstream <project | files...> --device MODEL [--part CODE]
            --constraints FILE [--top TOP] [--tool PATH] [-o DIR]
       fpgaflow build --external <same arguments>
       fpgaflow build --native <same arguments>
       fpgaflow bitstream --native <same arguments>

--native selects only additional open routes. Use 'devices --status native'
and 'devices --device MODEL' for exact packages. There is no vendor fallback.
  Certus-NX uses .pdc, Virtex-7 .xdc, Spartan .ucf, GAL, ATF, GreenPAK and CoolRunner
  .pcf, open Altera flows .tsv. EOS-S3 options are below. --tool selects the
  installed folder. Use Linux paths for MAX, Cyclone 10 LP, OpenFPGA and EOS-S3.
  Certus-NX, Spartan and EOS-S3 accept --seeds 1..8 for a placement and routing search.
  Native Spartan accepts --opt-goal speed|area|fast, --effort normal|high,
  --seed N (first seed, default 1), --startup-clk Cclk|JtagClk|UserClk
  and --prom-bin for the raw design.bin payload in addition to design.bit.
  Default startup uses Cclk. Choose the clock for your configuration mode.
  CPLD routes with data sheet timing accept --freq MHz as a clock target.
  They write no image when the estimate misses it.
  EOS-S3 accepts repeated --extra FILE for local include and memory files.
  The regular checked targets still use 'build' directly.

Build a programming file with a separately installed implementation tool.
Use only trusted HDL and constraints. Vendor constraints can execute Tcl.
Use 'devices --status external' and 'devices --device MODEL' to see drivers.
Requires Python 3. A project supplies DEVICE, TOP, SRCS, CLK and FREQ.

Quartus: --device may be an exact order code. Supply a location-only QSF,
  --clock PORT --freq MHz --io-standard NAME. Available I/O standards:
  '3.3-V LVTTL', '3.3-V LVCMOS', '2.5 V', '1.8 V', '1.5 V', '1.2 V'.
  --tool selects quartus_sh. QUARTUS_SH or PATH are also supported.
Vivado: --device XCZU7EV --part xczu7ev-ffvc1156-2-e, with trusted .xdc.
ISE: --device XC6SLX9 --part xc6slx9-2-tqg144, with .ucf and an ISE bin
  directory for --tool. Vivado and Radiant use an executable for --tool.
  ISE 10.1 is required for Virtex, Virtex-E, Virtex-II/Pro and Spartan-II/E.
Achronix ACE: --device HD1000 --part AC22iHD1000-F53C3 --constraints pins.pdc
  --sdc clock.sdc. Requires Yosys and the exact part in the ACE device library.
Anlogic: --device EG4S20BG256 --constraints pins.adc --sdc clock.sdc.
  Other packages require --project board.al and its matching exported Tcl.
Radiant: --device LIFCL-33-8USG84C with a complete .pdc.
Libero SoC: --device DIE --package PKG --speed STD|-1 --voltage V --range RANGE
  --constraints pins.pdc --sdc clocks.sdc. Select the actual die voltage and grade.
Efinity: bitstream project.xml --device Ti60 --part Ti60F225. Supply a trusted
  self-contained Efinity project. --tool selects the efx_run.py launcher.
NanoXplore: --device NX1H35AS --constraints pins.json --tool PATH_TO_NXPYTHON.
  Verilog only. NX1H140ATSP and NX2H540TSC are also recognized.
QuickLogic: --device EOS-S3 --part EOS-S3-PD64 --constraints pins.pcf
  --clock clk --freq 10 (or --no-clock) --tool /path/to/quicklogic.
  On Windows set FPGAFLOW_WSL_DISTRO if using a distro other than Ubuntu-24.04.
Drivers other than Quartus and QuickLogic are experimental with offline tests.

Use a new or empty output directory. Success returns 3 (unverified image)
with bitstream.json, reports and the programming image. No programming is performed.
";

pub(super) fn run(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{HELP}");
        return EXIT_OK;
    }
    let a = parse_args(
        rest,
        &[
            "--device",
            "--top",
            "--part",
            "--package",
            "--speed",
            "--range",
            "--voltage",
            "--sdc",
            "--project",
            "--constraints",
            "--tool",
            "--clock",
            "--freq",
            "--io-standard",
            "--seeds",
            "--opt-goal",
            "--seed",
            "--effort",
            "--startup-clk",
            "--extra",
            "--out",
        ],
        &["--no-clock", "--native", "--prom-bin"],
        &[("-o", "--out")],
    )
    .unwrap_or_else(|e| usage_error("bitstream", &e));
    let value = |k: &str| a.value(k).unwrap_or_default().to_string();
    if let Some((flag, _)) = a
        .values
        .iter()
        .find(|(k, v)| k.as_str() != "--extra" && v.len() > 1)
    {
        usage_error("bitstream", &format!("Specify {flag} only once"));
    }
    let mut req = Request {
        native: a.flag("--native"),
        seeds: a.value("--seeds").map(|s| {
            s.parse::<u8>()
                .ok()
                .filter(|v| (1..=8).contains(v))
                .unwrap_or_else(|| {
                    usage_error("bitstream", "--seeds requires an integer from 1 to 8")
                })
        }),
        spartan: vendor::SpartanOptions {
            opt_goal: value("--opt-goal"),
            effort: value("--effort"),
            startup_clk: value("--startup-clk"),
            seed: a.value("--seed").map(|s| {
                s.parse::<u32>().ok().filter(|n| *n > 0).unwrap_or_else(|| {
                    usage_error("bitstream", "--seed must be a positive integer")
                })
            }),
            prom_bin: a.flag("--prom-bin"),
        },
        extras: a
            .values
            .get("--extra")
            .into_iter()
            .flatten()
            .map(PathBuf::from)
            .collect(),
        device: value("--device"),
        top: value("--top"),
        part: value("--part"),
        package: value("--package"),
        speed: value("--speed"),
        range: value("--range"),
        voltage: value("--voltage"),
        sdc: PathBuf::from(value("--sdc")),
        project_file: PathBuf::from(value("--project")),
        constraints: PathBuf::from(value("--constraints")),
        clock: value("--clock"),
        no_clock: a.flag("--no-clock"),
        mhz: value("--freq"),
        io_standard: value("--io-standard"),
        tool: a.value("--tool").map(PathBuf::from),
        ..Default::default()
    };
    let xml = a.positional.len() == 1 && a.positional[0].to_ascii_lowercase().ends_with(".xml");
    if a.positional.is_empty() || xml == a.value("--constraints").is_some() {
        usage_error(
            "bitstream",
            "provide a project or HDL files and exactly one --constraints FILE",
        );
    }
    if xml {
        req.constraints = PathBuf::from(&a.positional[0]);
    } else if a.positional.len() == 1 && Path::new(&a.positional[0]).is_dir() {
        req.project(Path::new(&a.positional[0]))
            .unwrap_or_else(|e| die(e.0, &e.1));
    } else {
        req.sources = a.positional.iter().map(PathBuf::from).collect();
    }
    let rows = devices(&repo_root());
    if let Ok((row, _)) = engine::resolve_device(&rows, &req.device) {
        if let Some(driver) = if req.native {
            Backend::native_for_device(row)
        } else {
            Backend::for_device(row)
        } {
            if req.no_clock
                && (driver != Backend::QuickLogic
                    || a.value("--clock").is_some()
                    || a.value("--freq").is_some())
            {
                usage_error(
                    "bitstream",
                    "--no-clock is only for combinational EOS-S3 builds without --clock or --freq",
                );
            }
            for key in a.values.keys() {
                let applies = match key.as_str() {
                    "--clock" => matches!(driver, Backend::Quartus | Backend::QuickLogic),
                    "--freq" => {
                        matches!(driver, Backend::Quartus | Backend::QuickLogic)
                            || matches!(driver, Backend::Open(flow) if flow.timed())
                    }
                    "--io-standard" => driver == Backend::Quartus,
                    "--package" | "--speed" | "--voltage" | "--range" => driver == Backend::Libero,
                    "--sdc" => matches!(driver, Backend::Libero | Backend::Anlogic | Backend::Ace),
                    "--project" => driver == Backend::Anlogic,
                    _ => true,
                };
                if !applies {
                    usage_error(
                        "bitstream",
                        &format!("{} does not use {key}", driver.name()),
                    );
                }
            }
        }
    }
    let out = a.value("--out").map(Path::new);
    if let Some(path) = out {
        vendor::check_output(path).unwrap_or_else(|e| die(core::EXIT_BUILD_FAILED, &e.to_string()));
    }
    let report =
        vendor::run(&req, &rows, &AtomicBool::new(false)).unwrap_or_else(|e| die(e.0, &e.1));
    if let Some(path) = out {
        report.export(path).unwrap_or_else(|e| {
            die(
                core::EXIT_BUILD_FAILED,
                &format!("Cannot export to {}: {e}", path.display()),
            )
        });
    }
    let dest = out.unwrap_or(&report.dir);
    for warning in &report.notices {
        eprintln!("{warning}");
    }
    if let Some(hash) = &report.prom_sha256 {
        println!(
            "Unverified PROM image  {}\nSHA-256  {hash}",
            dest.join("design.bin").display()
        );
    }
    println!(
        "{}  {}  {} bytes  {:.2} s\nUnverified image  {}\nSHA-256  {}\n{}",
        report.backend,
        report.part,
        report.bytes,
        report.elapsed_s,
        dest.join(report.image).display(),
        report.sha256,
        report.limits
    );
    core::EXIT_NOT_RUN
}
