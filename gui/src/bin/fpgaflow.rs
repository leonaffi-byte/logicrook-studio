// SPDX-License-Identifier: MPL-2.0
//! fpgaflow: the command-line front end of the native build engine. Lattice iCE40, ECP5,
//! MachXO2/3/3D and Nexus: Verilog/VHDL and a pin file to a bitstream, a timing figure, a
//! simulation check and a formal check.
//!
//! Exit status (as the Python CLI bin/fpgaflow): 0 everything ran and passed; 1 a check failed or
//! the clock target was missed; 2 refused before starting; 3 built, but a check or the timing
//! verdict did not run; 4 the build or requested export failed.

use fpgaflow_studio::core::{
    self, find_repo_root as repo_root, BuildEvent, BuildReport, BuildRequest, DeviceRow, SimEvent, SimMode, SimRequest, Verdict,
    EXIT_FAILED, EXIT_OK, EXIT_REFUSED,
};
use fpgaflow_studio::engine::{self, NativeToolchain};
use fpgaflow_studio::scope::{client, protocol::Capture, settings::{hex, Probe, ScopeMap, Settings}};
use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process;
use std::time::Duration;
use std::sync::{atomic::AtomicBool, mpsc, Arc, Mutex};

// The standard macros panic when the reader stops early, as in `fpgaflow boards | head`.
macro_rules! print {
    ($($arg:tt)*) => { crate::write_out(format_args!($($arg)*)) };
}
macro_rules! println {
    () => { print!("\n") };
    ($($arg:tt)*) => { print!("{}\n", format_args!($($arg)*)) };
}

fn write_out(text: std::fmt::Arguments) {
    use std::io::{ErrorKind, Write};
    match std::io::stdout().write_fmt(text) {
        Ok(()) => {}
        // The reader of a pipe has closed it. The command did not run to its end.
        Err(e) if e.kind() == ErrorKind::BrokenPipe => process::exit(EXIT_FAILED),
        Err(e) => die(EXIT_FAILED, &format!("cannot write the output: {e}")),
    }
}

#[path = "fpgaflow/system.rs"]
mod system;
#[path = "fpgaflow/synth.rs"]
mod synth;
#[path = "fpgaflow/bitstream.rs"]
mod bitstream;

const VERSION: &str = env!("CARGO_PKG_VERSION");

const MAIN_HELP: &str = "\
fpgaflow - native FPGA synthesis, implementation and verification.
Run 'devices' for the available stages on each target.

Usage: fpgaflow <command> [options]

Commands:
  boards       list presets or create a board project
  ip           browse or export portable Verilog modules
  graph        check a block diagram or generate Verilog
  synth        map HDL to a family netlist without placement or routing
  bitstream    run an external implementation tool and export an unverified image
  build        synthesize, place & route, pack, time, and verify a design
  sim          simulate Verilog (Icarus) or VHDL-2008 (GHDL), with a VCD waveform
  lint         check HDL sources for errors and warnings
  scope        list signals, or capture them from a board with the live analyzer
  system       generate a small RISC-V computer from system.json
  constraints  translate pin/clock constraints between PCF, LPF, PDC, SDC, XDC, CST, CCF and QSF
  devices      list the supported FPGA families and devices
  doctor       check the installed tools and databases
  db           list, install and remove the chip databases of each device family
  pack         manage chip databases and optional family & tool packs (alias: packs)
  version      print the version
  help         show help for a command (fpgaflow help build)

Exit status: 0 everything ran and passed; 1 a check failed or the clock target was missed;
2 refused (nothing done); 3 built, but a check or timing did not run; 4 the build or requested export failed.
";

const BUILD_HELP: &str = "\
Usage: fpgaflow build <design-dir | files...> [options]

A design directory holds design.cfg (TOP, DEVICE, PACKAGE, SRCS, CLK, FREQ) and a pin file.
Files: Verilog (.v .sv), VHDL (.vhd .vhdl) and constraints (.pcf .lpf .pdc .sdc .xdc .cst .ccf .qsf).

Options:
  --native               additional vendor-free targets (see 'fpgaflow help bitstream')
  --external             use a separate vendor flow (see 'fpgaflow help bitstream')
  Gowin with OSS CAD Suite and pins.cst. Set FPGAFLOW_GOWIN to the suite root.
  Xilinx 7-series with OpenXC7 and pins.xdc: Artix-7, Spartan-7, Kintex-7, Zynq-7000 PL.
  Examples: --device xc7a35tcpg236-1, xc7s25csga324-1, xc7k70tfbg484-1, xc7z020clg400-1.
  XC7A12T, XC7A15T, XC7A25T and XC7A75T also require the LogicRook optimized router.
  --device DEV           device or full part number (`fpgaflow devices`); required with files
  --package PKG          package (e.g. tq144, CABGA256, or an ordering code such as BG256)
  --top NAME             top module or entity
  --freq MHZ             clock target in MHz (default: design.cfg FREQ, else 50)
  --seeds N              place & route seeds run in parallel (overrides --effort)
  --objective MODE       performance (default), minimum-area for ECP5, 7-series and Gowin
                         balanced and automatic for ECP5 and 7-series
                         fast-build for 7-series and Gowin
  --effort LEVEL         fast | default | high (iCE40 4/8/16 seeds, others 2/4/8)
  --constraints FILE     an extra constraint file (may be repeated)
  -o, --out DIR          copy the bitstream, logs and flow.json report to DIR
  --auto-pins            choose package pins automatically (trial build, not for a board)
  --allow-unconstrained  let nextpnr place ports that have no pin constraint
  --rebuild              run every requested stage even if verified results are cached
  --no-check             skip the simulation check and the formal check (exit 3)
  --no-formal            skip the formal check (exit 3)
  --no-program           give a system a program that only waits
  --cc PATH              the C compiler for a system's program
  --scope                attach the live analyzer described by scope.json (iCE40 and ECP5).
                         Not tested on a physical board
  -q, --quiet            print only the summary
";

const SIM_HELP: &str = "\
Usage: fpgaflow sim <dir | files...> [options]

Without a testbench a stimulus-only testbench is generated (pseudo-random inputs, no
expected values: it shows that the design simulates, not that it is right).

Options:
  --tb FILE        your Verilog testbench
  --vhdl           simulate VHDL-2008 with GHDL (automatic for .vhd/.vhdl files)
  --top-tb NAME    VHDL testbench entity (default: detected)
  --stop TIME      VHDL stop time (default 10us)
  --post DIR       simulate the post-route netlist of a build directory
  --vcd FILE       copy the VCD waveform to FILE
  --timeout S      stop the simulation after S seconds (default 600, 0 = none)
";

const LINT_HELP: &str = "\
Usage: fpgaflow lint <files...>

Checks Verilog/SystemVerilog with Icarus Verilog and VHDL with GHDL. Exit 1 on errors or if
the requested sources could not be checked.
";

const CONSTRAINTS_HELP: &str = "\
Usage: fpgaflow constraints <file> --to <pcf|lpf|pdc|sdc|xdc|cst|ccf|qsf> [-o OUT] [--from FMT]

Translates pin and clock constraints. The input format comes from the file extension unless
--from is given. Without -o the result is printed.
";

const DEVICES_HELP: &str = "\
Usage: fpgaflow devices [--family NAME] [--device NAME] [--status STATUS] [--long]
       fpgaflow devices --device XC7A12T --pins CPG238
       fpgaflow devices --device GW1NR-9C --pins QFN88P
       fpgaflow devices --device GW1NZ-ZV1FN32I2 --pins
       fpgaflow devices --device XC7A12TCPG238-1 --pins
       fpgaflow devices --device 5CEBA4F23C8 --pins

Lists the native device catalogs, available flows and verification status.
  --family NAME   only this family (substring, e.g. ecp5, machxo)
  --device NAME   one device in full
  --pins [PACKAGE]  list 7-series, Gowin or Cyclone V pins offline. A full part number supplies the package.
  --status S      checked, check-only, build-only, native, external, synth-only, untried or blocked
  native          additional vendor-free routes for exact parts via build --native
  external        optional vendor implementation, requires a separate installation
  --long          do not shorten the last column
";

const DB_HELP: &str = "\
Usage: fpgaflow db [list]
       fpgaflow db install <family...|all>
       fpgaflow db install --file PACK.tar.gz
       fpgaflow db remove <family...>
       fpgaflow db path

Each device family needs its chip database: iCE40 (ice40), ECP5 (ecp5), MachXO2/3/3D (machxo)
and Nexus (nexus). A full bundle has them all; otherwise install the ones you use. `install`
downloads the pack of this release and checks its SHA-256; `--file` installs a pack you
downloaded (fpgaflow-db-<family>-<version>.tar.gz). Packs go in a per-user folder (`db path`;
FPGAFLOW_DB_DIR overrides it). FPGAFLOW_DB_URL sets the address packs are downloaded from.
";

const PACK_HELP: &str = "\
Usage: fpgaflow pack [list]
       fpgaflow pack status [ID]
       fpgaflow pack install <ID...>
       fpgaflow pack install [ID] --file ARCHIVE.tar.gz
       fpgaflow pack link <ID> <DIR>
       fpgaflow pack unlink <ID>
       fpgaflow pack remove <ID...>
       fpgaflow pack dir

Unified manager for core Lattice chip databases and optional family & tool packs.
Alias: `fpgaflow packs ...`.

Core Lattice chip databases:
  ice40, ecp5, machxo, nexus

Optional family & tool packs:
  openxc7      AMD/Xilinx 7-Series (nextpnr-xilinx, prjxray-db, bitread; env: FPGAFLOW_OPENXC7)
  gowin        Gowin OSS CAD Suite (nextpnr-himbaechel, gowin_pack; env: FPGAFLOW_GOWIN)
  cyclonev     Intel Cyclone V (nextpnr-mistral; env: FPGAFLOW_MISTRAL)
  gatemate     Cologne Chip GateMate (nextpnr-himbaechel, gmpack; env: FPGAFLOW_GATEMATE)
  simulators   HDL Simulators (iverilog/vvp, ghdl; env: FPGAFLOW_SIMULATORS)
  programmer   Hardware Programmers (openFPGALoader, iceprog, ecpprog; env: FPGAFLOW_PROGRAMMER)
  riscv        RISC-V Firmware Compiler (clang+ld.lld or riscv-none-elf-gcc; env: FPGAFLOW_RISCV)

Precedence: explicit environment variables always take highest priority, followed by linked
folders (`packs.json`), managed installs (`pack dir`; FPGAFLOW_PACKS_DIR overrides it),
bundled toolchain tools, and system PATH.

`link` validates that DIR contains the expected tools and saves its canonical path without
copying files; `unlink` removes the link without deleting DIR. `remove` deletes only managed
installs. `status <ID>` exits 0 if available, 1 if not installed.
";

const DOCTOR_HELP: &str = "\
Usage: fpgaflow doctor

Checks the bundled tools and databases. Exit 1 when something required is missing.
";

/// A parsed command line: positional arguments, valued options and switches.
#[derive(Debug, Default, PartialEq)]
struct Args {
    positional: Vec<String>,
    values: BTreeMap<String, Vec<String>>,
    flags: Vec<String>,
}

impl Args {
    fn value(&self, k: &str) -> Option<&str> {
        self.values.get(k).and_then(|v| v.last()).map(|s| s.as_str())
    }
    fn all(&self, k: &str) -> Vec<String> {
        self.values.get(k).cloned().unwrap_or_default()
    }
    fn flag(&self, k: &str) -> bool {
        self.flags.iter().any(|f| f == k)
    }
}

/// The `bitstream` arguments of a build with `--native` or `--external`, which can stand anywhere
/// before `--`. `--external` only selects the command, `--native` is also one of its options.
fn separate_route(rest: &[String]) -> Option<Vec<String>> {
    let options = rest.iter().position(|s| s == "--").unwrap_or(rest.len());
    let at = rest[..options].iter().position(|s| s == "--native" || s == "--external")?;
    let mut args = rest.to_vec();
    if args[at] == "--external" {
        args.remove(at);
    }
    Some(args)
}

/// Parses `argv` against the options a command takes. `valued` and `switches` hold long names
/// (`--freq`); `aliases` maps short names (`-o`) to long ones. `--name=value` is accepted; `--`
/// ends the options.
fn parse_args(
    argv: &[String],
    valued: &[&str],
    switches: &[&str],
    aliases: &[(&str, &str)],
) -> Result<Args, String> {
    let mut a = Args::default();
    let mut i = 0;
    let mut only_positional = false;
    while i < argv.len() {
        let arg = &argv[i];
        i += 1;
        if only_positional || arg == "-" || !arg.starts_with('-') {
            a.positional.push(arg.clone());
            continue;
        }
        if arg == "--" {
            only_positional = true;
            continue;
        }
        let (name, inline) = match arg.split_once('=') {
            Some((n, v)) if n.starts_with("--") => (n.to_string(), Some(v.to_string())),
            _ => (arg.clone(), None),
        };
        let name = aliases
            .iter()
            .find(|(s, _)| *s == name)
            .map(|(_, l)| l.to_string())
            .unwrap_or(name);
        if valued.contains(&name.as_str()) {
            let v = match inline {
                Some(v) => v,
                None => {
                    let v = argv.get(i).cloned().ok_or_else(|| format!("{} needs a value", name))?;
                    i += 1;
                    v
                }
            };
            a.values.entry(name).or_default().push(v);
        } else if switches.contains(&name.as_str()) {
            if inline.is_some() {
                return Err(format!("{} takes no value", name));
            }
            a.flags.push(name);
        } else {
            return Err(format!("unknown option '{}'", arg));
        }
    }
    Ok(a)
}

fn parse_num<T: std::str::FromStr>(a: &Args, k: &str) -> Result<Option<T>, String> {
    match a.value(k) {
        None => Ok(None),
        Some(v) => v
            .trim()
            .parse::<T>()
            .map(Some)
            .map_err(|_| format!("{}: '{}' is not a valid number", k, v)),
    }
}

fn die(code: i32, msg: &str) -> ! {
    eprintln!("fpgaflow: {}", msg);
    process::exit(code);
}

fn usage_error(cmd: &str, msg: &str) -> ! {
    eprintln!("fpgaflow {}: {}", cmd, msg);
    eprintln!("Try 'fpgaflow help {}'.", cmd);
    process::exit(EXIT_REFUSED);
}

fn wants_help(rest: &[String]) -> bool {
    rest.iter().any(|a| a == "-h" || a == "--help")
}

fn devices(root: &Path) -> Vec<DeviceRow> {
    core::read_devices_checked(root).unwrap_or_else(|e| die(EXIT_REFUSED, &e))
}

fn toolchain(root: &Path) -> NativeToolchain {
    NativeToolchain::detect(root).unwrap_or_else(|| {
        die(
            EXIT_REFUSED,
            &format!(
                "the native toolchain (toolchain/bin with fpgaflow-synth) was not found next to the executable \
                 or in {}. Set FPGAFLOW_TOOLCHAIN to its directory.",
                root.join("toolchain").display()
            ),
        )
    })
}

const SCOPE_HELP: &str = "\
Usage: fpgaflow scope signals PROJECT [--json]
       fpgaflow scope ports
       fpgaflow scope capture PROJECT (--port NAME | --raw FILE) [options] -o OUT

signals  lists what can be probed, with the clock of each register output.
ports    lists the serial ports of this computer.
capture  records the probes of scope.json from a board running a debug build
         (fpgaflow build PROJECT --scope). OUT ends in .ffs or .vcd. Existing files are kept.

The analyzer has not been tested on a physical board.

Options:
  --port NAME             serial port, for example COM5 or /dev/ttyUSB1
  --raw FILE              decode bytes recorded from the analyzer instead
  --trigger NAME=PATTERN  one letter per bit, highest bit first. May be repeated.
                          x ignore, 0 low, 1 high. One-bit probes also accept
                          r rising, f falling, e either edge. Default: scope.json
  --pre N                 samples before the trigger. Default: scope.json
  --now                   capture at once, without waiting for the trigger
  --timeout SECONDS       how long to wait for the capture (default 60)

Exit status: 0 captured; 1 no capture in time or a device error; 2 refused; 130 cancelled.
";

fn cmd_scope(args: &[String]) -> i32 {
    if wants_help(args) {
        print!("{SCOPE_HELP}");
        return EXIT_OK;
    }
    match args.split_first().map(|(command, rest)| (command.as_str(), rest)) {
        Some(("signals", rest)) => scope_signals(rest),
        Some(("ports", [])) => scope_ports(),
        Some(("ports", _)) => usage_error("scope", "ports takes no arguments"),
        Some(("capture", rest)) => scope_capture(rest),
        _ => usage_error("scope", "use signals, ports or capture"),
    }
}

fn scope_project(a: &Args) -> PathBuf {
    match &a.positional[..] {
        [dir] => PathBuf::from(dir),
        _ => usage_error("scope", "give one project directory"),
    }
}

fn scope_signals(args: &[String]) -> i32 {
    let a = parse_args(args, &[], &["--json"], &[]).unwrap_or_else(|e| usage_error("scope", &e));
    let project = scope_project(&a);
    let root = repo_root();
    let req = BuildRequest { root: root.clone(), design_dir: Some(project), ..Default::default() };
    let design = engine::list_signals(&toolchain(&root), &devices(&root), &req, &AtomicBool::new(false))
        .unwrap_or_else(|e| die(EXIT_REFUSED, &e));
    if a.flag("--json") {
        println!("{}", serde_json::to_string_pretty(&design).unwrap_or_default());
        return EXIT_OK;
    }
    let width = design.signals.iter().map(|s| s.name.len()).max().unwrap_or(0).clamp(6, 40);
    println!("{:<width$}  {:<9}  {:<20}  Source", "Signal", "Range", "Clock");
    for s in &design.signals {
        let range = if s.width == 1 && s.lsb == 0 { String::new() } else { format!("[{}:{}]", s.msb, s.lsb) };
        println!("{:<width$}  {:<9}  {:<20}  {}", s.name, range, s.clock.as_deref().unwrap_or("not checked"), s.src);
    }
    EXIT_OK
}

fn scope_ports() -> i32 {
    let ports = client::ports().unwrap_or_else(|e| die(EXIT_FAILED, &e));
    if ports.is_empty() {
        println!("No serial ports found.");
    }
    for p in ports {
        println!("{:<16} {}", p.name, p.detail);
    }
    EXIT_OK
}

/// Applies NAME=PATTERN to the probe with that name, or with that name and range.
fn set_trigger(s: &mut Settings, text: &str) -> Result<(), String> {
    let (name, pattern) = text.split_once('=').ok_or_else(|| format!("--trigger {text}: use NAME=PATTERN"))?;
    let label = |p: &Probe| format!("{}[{}:{}]", p.name, p.msb, p.lsb);
    let found: Vec<usize> = (0..s.probes.len())
        .filter(|&i| s.probes[i].name == name || label(&s.probes[i]) == name)
        .collect();
    match found[..] {
        [i] => s.probes[i].trigger = pattern.into(),
        [] => {
            let known: Vec<_> = s.probes.iter().map(|p| p.name.as_str()).collect();
            return Err(format!("--trigger: {name} is not a probe in scope.json. Probes: {}", known.join(", ")));
        }
        _ => {
            let known: Vec<_> = found.iter().map(|&i| label(&s.probes[i])).collect();
            return Err(format!("--trigger: {name} has several probes. Use {}", known.join(" or ")));
        }
    }
    Ok(())
}

fn scope_capture(args: &[String]) -> i32 {
    let refuse = |e: String| -> ! { die(EXIT_REFUSED, &e) };
    let a = parse_args(args, &["--port", "--raw", "--trigger", "--pre", "--timeout", "--out"], &["--now"], &[("-o", "--out")])
        .unwrap_or_else(|e| usage_error("scope", &e));
    let project = scope_project(&a);
    let Some(out) = a.value("--out").map(PathBuf::from) else { usage_error("scope", "choose an output file with -o") };
    let vcd = match out.extension().and_then(|e| e.to_str()).map(str::to_ascii_lowercase).as_deref() {
        Some("vcd") => true,
        Some("ffs") => false,
        _ => usage_error("scope", "the output file must end in .ffs or .vcd"),
    };
    if out.exists() {
        refuse(format!("{} already exists", out.display()));
    }
    let seconds: f64 = parse_num(&a, "--timeout").unwrap_or_else(|e| usage_error("scope", &e)).unwrap_or(60.0);
    if !(seconds > 0.0 && seconds <= 1e6) {
        usage_error("scope", "--timeout must be a positive number of seconds");
    }
    let wait = Duration::from_secs_f64(seconds);
    let capture = match (a.value("--port"), a.value("--raw")) {
        (None, Some(raw)) => {
            if a.flag("--now") || a.value("--pre").is_some() || !a.all("--trigger").is_empty() {
                usage_error("scope", "--raw decodes a finished recording. It takes no trigger options");
            }
            let link = client::FileLink::open(Path::new(raw)).unwrap_or_else(|e| refuse(e));
            read_capture(link, &project, None, false, wait)
        }
        (Some(port), None) => {
            let mut s = Settings::load(&project).unwrap_or_else(|e| refuse(e));
            for trigger in a.all("--trigger") {
                set_trigger(&mut s, &trigger).unwrap_or_else(|e| refuse(e));
            }
            if let Some(pre) = parse_num(&a, "--pre").unwrap_or_else(|e| usage_error("scope", &e)) {
                s.pre = pre;
            }
            s.validate().unwrap_or_else(|e| refuse(e));
            #[cfg(windows)]
            exit_on_ctrl_c();
            client::SerialLink::open(port).and_then(|link| read_capture(link, &project, Some(&s), a.flag("--now"), wait))
        }
        _ => usage_error("scope", "choose --port or --raw"),
    };
    let capture = capture.unwrap_or_else(|e| die(EXIT_FAILED, &e));
    let data = if vcd { capture.to_vcd().into_bytes() } else { capture.to_ffs() };
    use std::io::Write;
    fs::OpenOptions::new().create_new(true).write(true).open(&out)
        .and_then(|mut f| f.write_all(&data))
        .unwrap_or_else(|e| die(EXIT_FAILED, &format!("Cannot write {}: {e}", out.display())));
    println!(
        "Captured {} samples of {} probe bits, {} at sample {}. Saved {}",
        capture.samples.len(),
        capture.map.width(),
        if capture.forced { "started" } else { "triggered" },
        capture.trigger,
        out.display()
    );
    EXIT_OK
}

/// Without settings the link holds a recording, which needs no commands.
fn read_capture(
    link: impl client::Link, project: &Path, settings: Option<&Settings>, now: bool, wait: Duration,
) -> Result<Capture, String> {
    let mut device = client::Client::new(link, client::SERIAL_REPLY);
    let id = device.identify()?;
    let map = ScopeMap::find(project, &id.hash)?.unwrap_or_else(|| die(
        EXIT_REFUSED,
        &format!("{} has no probe map {}. {}", project.display(), hex(&id.hash), client::OTHER_PROJECT),
    ));
    if let Some(s) = settings {
        client::check_image(&map, s).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
        // An interrupted earlier run can leave the core armed.
        device.stop()?;
        device.start(s)?;
        if now {
            device.trigger_now()?;
        } else {
            println!("Waiting for the trigger");
        }
    }
    if let Some(capture) = device.poll(&map, wait)? {
        return Ok(capture);
    }
    if settings.is_some() {
        device.stop()?;
    }
    Err(format!("No trigger within {} s. Check the trigger, or use --now.", wait.as_secs_f64()))
}

/// Windows has no exit status for Ctrl+C that a shell script can compare with 130.
#[cfg(windows)]
fn exit_on_ctrl_c() {
    use windows_sys::Win32::System::Console::SetConsoleCtrlHandler;
    unsafe extern "system" fn handler(_: u32) -> i32 {
        process::exit(core::EXIT_CANCELLED)
    }
    // SAFETY: the handler is a plain function that lives as long as the process.
    unsafe { SetConsoleCtrlHandler(Some(handler), 1) };
}

const GRAPH_HELP: &str = "\
Usage: fpgaflow graph --example NEW.json
       fpgaflow graph --check GRAPH.json
       fpgaflow graph --export GRAPH.json NEW.v

Save or open the diagram in IP catalog > Diagram. The exported module is graph_top.
";

fn cmd_graph(args:&[String])->i32 {
    use fpgaflow_studio::graph::Graph;
    use std::io::Write;
    if wants_help(args) {print!("{GRAPH_HELP}");return EXIT_OK;}
    let load=|file:&str| {
        let data=fs::read_to_string(file).unwrap_or_else(|e|die(EXIT_FAILED,&e.to_string()));
        Graph::parse(&data).unwrap_or_else(|e|die(EXIT_REFUSED,&e))
    };
    let (file,result)=match args {
        [flag,file] if flag=="--example" => (file,Graph::default().json()),
        [flag,input,file] if flag=="--export" => (file,load(input).hdl()),
        [flag,input] if flag=="--check" => {
            let g=load(input);
            println!("Valid graph with {} blocks and {} links",g.blocks.len(),g.links.len());
            return EXIT_OK;
        }
        _ => usage_error("graph","expected --example, --check or --export"),
    };
    let data=result.unwrap_or_else(|e|die(EXIT_REFUSED,&e));
    fs::OpenOptions::new().create_new(true).write(true).open(file)
        .and_then(|mut f|f.write_all(data.as_bytes()))
        .unwrap_or_else(|e|die(EXIT_FAILED,&format!("Cannot write {file}: {e}")));
    println!("Created {file}");
    EXIT_OK
}

const IP_HELP: &str = "\
Usage: fpgaflow ip [SEARCH]
       fpgaflow ip --export ID NEW_DIRECTORY
       fpgaflow ip --export-all NEW_DIRECTORY
       fpgaflow ip --export-pipelined ID NEW_DIRECTORY

Exports ISC-licensed Verilog with the notice in each file. Use Studio to adjust configurable defaults.
";

fn cmd_ip(args: &[String]) -> i32 {
    use fpgaflow_studio::ip::CATALOG;
    if wants_help(args) {
        print!("{IP_HELP}");
        return EXIT_OK;
    }
    let (entries, dest) = match args {
        [flag, id, dir] if flag == "--export" || flag == "--export-pipelined" => {
            let entry = CATALOG.iter().find(|e| e.id == id)
                .unwrap_or_else(|| usage_error("ip", "unknown module ID"));
            if flag == "--export-pipelined" && entry.pipeline().is_none() {
                usage_error("ip", "pipeline variants are available for fir_smoother, population_count and signed_product");
            }
            (vec![entry], dir)
        }
        [flag, dir] if flag == "--export-all" => (CATALOG.iter().collect(), dir),
        _ if !args.iter().any(|x| x.starts_with('-')) => {
            let query = args.join(" ");
            for entry in CATALOG.iter().filter(|e| e.matches(&query)) {
                println!("{:<24} {:<15} {}", entry.id, entry.category, entry.description);
            }
            return EXIT_OK;
        }
        _ => usage_error("ip", "see fpgaflow help ip"),
    };
    let dir = Path::new(dest);
    fs::create_dir(dir).unwrap_or_else(|e| die(EXIT_FAILED, &format!("Cannot create {dest}: {e}")));
    for entry in entries {
        let file = dir.join(format!("{}.v", entry.id));
        let code = if args[0] == "--export-pipelined" {
            entry.pipeline().unwrap().0
        } else { &entry.code };
        fs::write(&file, code).unwrap_or_else(|e| die(EXIT_FAILED, &format!("Cannot write {}: {e}", file.display())));
        println!("{}", file.display());
    }
    EXIT_OK
}

const BOARDS_HELP: &str = "\
Usage: fpgaflow boards [--popular | --virtual]
       fpgaflow boards --create ID NEW_DIRECTORY [blinky|counter|pwm|uart|scope|riscv|empty] [verilog|systemverilog|vhdl]

List build presets, survey results (--popular) or all Studio panels (--virtual).
Create an editable project with a clock and board pin constraints.
The scope template requires Verilog and a mapped UART transmit pin.
The riscv template targets ice40hx8k and includes the boot ROM.
Check the board revision, jumpers and bank voltages before programming.
";

fn cmd_boards(args: &[String]) -> i32 {
    use fpgaflow_studio::workspace::{generate_project_files, ProjectLang, ProjectTemplate, BOARD_PRESETS};
    if wants_help(args) {
        print!("{BOARDS_HELP}");
        return EXIT_OK;
    }
    if args.is_empty() {
        for b in BOARD_PRESETS.iter() {
            println!("{:<18}  {:<33}  {}  {}  {} MHz", b.id, b.name, b.device, b.package, b.clk_mhz);
        }
        return EXIT_OK;
    }
    if args == ["--virtual"] {
        println!("Open Virtual FPGA in Studio and search for the panel name or ID.");
        println!("{:<18}  {:<36}  {:>9}  Hardware build", "ID", "Panel", "MHz");
        println!("{:<18}  {:<36}  {:>9}  simulation only", "generic", "Generic FPGA", 100);
        for b in fpgaflow_studio::workspace::virtual_boards() {
            let build = match b.flow {
                "simulation" => "simulation only",
                "gatemate" | "cyclonev" => "preview",
                _ => "preset",
            };
            println!("{:<18}  {:<36}  {:>9}  {build}", b.id, b.name, b.clk_mhz);
        }
        return EXIT_OK;
    }
    if args == ["--popular"] {
        println!("GitHub project survey, December 2026. Simulation-only boards are available in Studio.");
        for (rank, (key, name, count)) in fpgaflow_studio::workspace::popular_boards().enumerate() {
            let ids = BOARD_PRESETS.iter().filter(|b| b.board == key).map(|b| b.id).collect::<Vec<_>>();
            println!("{:2}  {:<35}  {:>6}  {}", rank + 1, name, count, if ids.is_empty() { "simulation only".to_string() } else { ids.join(", ") });
        }
        return EXIT_OK;
    }
    if !(3..=5).contains(&args.len()) || args[0] != "--create" {
        usage_error("boards", "use --create ID NEW_DIRECTORY [template] [language]");
    }
    let board = BOARD_PRESETS.iter().find(|b| b.id.eq_ignore_ascii_case(&args[1]))
        .unwrap_or_else(|| {
            if args[1].eq_ignore_ascii_case("generic")
                || fpgaflow_studio::workspace::virtual_boards().any(|b| b.id.eq_ignore_ascii_case(&args[1]))
            {
                usage_error("boards", "this panel is simulation only. Open Virtual FPGA in Studio or list hardware presets with fpgaflow boards");
            }
            usage_error("boards", "unknown board ID, see fpgaflow boards")
        });
    let template = match args.get(3).map(String::as_str).unwrap_or("blinky") {
        "blinky" => ProjectTemplate::Blinky,
        "counter" => ProjectTemplate::Counter,
        "pwm" => ProjectTemplate::Pwm,
        "empty" => ProjectTemplate::Empty,
        "riscv" => ProjectTemplate::UartHello,
        "scope" if board.uart_tx.is_some() => ProjectTemplate::UartHello,
        "scope" => usage_error("boards", "scope requires a UART TX assignment"),
        "uart" if board.uart_tx.is_some() => ProjectTemplate::UartHello,
        "uart" => usage_error("boards", "no UART TX assignment on this preset"),
        _ => usage_error("boards", "expected blinky, counter, pwm, uart, scope, riscv or empty"),
    };
    let language = match args.get(4).map(String::as_str).unwrap_or("verilog") {
        "verilog" => ProjectLang::Verilog,
        "systemverilog" => ProjectLang::SystemVerilog,
        "vhdl" => ProjectLang::Vhdl,
        _ => usage_error("boards", "expected verilog, systemverilog or vhdl"),
    };
    let files = if args.get(3).is_some_and(|s| s=="riscv") {
        if !matches!(language, ProjectLang::Verilog) {
            usage_error("boards", "riscv requires Verilog");
        }
        fpgaflow_studio::workspace::processor_project(board, "demo").unwrap_or_else(|e|usage_error("boards", &e))
    } else if args.get(3).is_some_and(|s| s=="scope") {
        if !matches!(language, ProjectLang::Verilog) {
            usage_error("boards", "scope requires Verilog");
        }
        fpgaflow_studio::scope::project(board, "demo").unwrap_or_else(|e|usage_error("boards", &e))
    } else {
        generate_project_files("demo", &board.target(), template, language)
    };
    let dir = Path::new(&args[2]);
    fs::create_dir(dir).unwrap_or_else(|err| die(EXIT_FAILED, &format!("Cannot create {}: {err}", dir.display())));
    for (name, text) in files {
        fs::write(dir.join(&name), text).unwrap_or_else(|err| die(EXIT_FAILED, &format!("Cannot write {name}: {err}")));
    }
    println!("Created {} for {}. Check the board revision before loading.\n{}", dir.display(), board.name, board.source);
    EXIT_OK
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let Some(cmd) = args.first().map(|s| s.as_str()) else {
        print!("{}", MAIN_HELP);
        process::exit(EXIT_REFUSED);
    };
    let rest = &args[1..];
    let code = match cmd {
        "-h" | "--help" | "help" => {
            let topic = rest.first().map(|s| s.as_str()).unwrap_or("");
            match help_text(topic) {
                Some(t) => {
                    print!("{}", t);
                    EXIT_OK
                }
                None => usage_error("help", &format!("no command '{}'", topic)),
            }
        }
        "-V" | "--version" | "version" => {
            println!("fpgaflow {} (native engine)", VERSION);
            EXIT_OK
        }
        "build" => match separate_route(rest) {
            Some(args) => bitstream::run(&args),
            None => cmd_build(rest),
        },
        "bitstream" => bitstream::run(rest),
        "synth" => synth::run(rest),
        "sim" => cmd_sim(rest),
        "lint" => cmd_lint(rest),
        "scope" => cmd_scope(rest),
        "system" => system::run(rest),
        "constraints" => cmd_constraints(rest),
        "boards" => cmd_boards(rest),
        "ip" => cmd_ip(rest),
        "graph" => cmd_graph(rest),
        "devices" => cmd_devices(rest),
        "doctor" => cmd_doctor(rest),
        "db" => cmd_db(rest),
        "pack" | "packs" => cmd_pack(rest),
        other => {
            eprintln!("fpgaflow: unknown command '{}'", other);
            eprintln!("Try 'fpgaflow help'.");
            EXIT_REFUSED
        }
    };
    process::exit(code);
}

fn help_text(topic: &str) -> Option<&'static str> {
    Some(match topic {
        "" => MAIN_HELP,
        "build" => BUILD_HELP,
        "bitstream" => bitstream::HELP,
        "synth" => synth::HELP,
        "sim" => SIM_HELP,
        "lint" => LINT_HELP,
        "scope" => SCOPE_HELP,
        "system" => system::HELP,
        "constraints" => CONSTRAINTS_HELP,
        "boards" => BOARDS_HELP,
        "ip" => IP_HELP,
        "graph" => GRAPH_HELP,
        "devices" => DEVICES_HELP,
        "doctor" => DOCTOR_HELP,
        "db" => DB_HELP,
        "pack" | "packs" => PACK_HELP,
        "version" => "Usage: fpgaflow version\n",
        "help" => "Usage: fpgaflow help [command]\n",
        _ => return None,
    })
}

// ---------------------------------------------------------------------------- build

fn cmd_build(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{}", BUILD_HELP);
        return EXIT_OK;
    }
    let a = parse_args(
        rest,
        &["--device", "--package", "--top", "--freq", "--seeds", "--effort", "--objective", "--constraints", "--out", "--cc"],
        &["--auto-pins", "--allow-unconstrained", "--no-check", "--no-formal", "--rebuild", "--quiet", "--scope", "--no-program"],
        &[("-o", "--out"), ("-q", "--quiet")],
    )
    .unwrap_or_else(|e| usage_error("build", &e));
    let freq: Option<f64> = parse_num(&a, "--freq").unwrap_or_else(|e| usage_error("build", &e));
    let seeds: Option<u32> = parse_num(&a, "--seeds").unwrap_or_else(|e| usage_error("build", &e));
    if let Some(f) = freq {
        if !(f.is_finite() && f > 0.0 && f < 10_000.0) {
            usage_error("build", "--freq must be a positive frequency in MHz");
        }
    }
    if seeds == Some(0) || seeds.map(|s| s > 256).unwrap_or(false) {
        usage_error("build", "--seeds must be between 1 and 256");
    }
    let mut objective = a.value("--objective").map(str::to_owned);
    let effort = a.value("--effort").unwrap_or("default").to_string();
    if !matches!(effort.as_str(), "fast" | "default" | "high") {
        usage_error("build", "--effort must be fast, default or high");
    }
    if a.positional.is_empty() {
        usage_error("build", "give a design directory or source files");
    }
    let root = repo_root();
    let rows = devices(&root);
    let tc = toolchain(&root);

    let mut device = a.value("--device").unwrap_or("").to_string();
    let mut package = a.value("--package").unwrap_or("").to_string();
    let mut top = a.value("--top").unwrap_or("").to_string();
    let mut target = freq;
    let extra_cons = a.all("--constraints");
    let (design_dir, custom_files) = if a.positional.len() == 1 && Path::new(&a.positional[0]).is_dir() {
        let ddir = PathBuf::from(&a.positional[0]);
        let cfg_p = ddir.join("design.cfg");
        if !cfg_p.is_file() {
            die(EXIT_REFUSED, &format!("{} has no design.cfg: give the source files instead", ddir.display()));
        }
        let cfg = core::parse_cfg(&cfg_p);
        if objective.is_none() && (device.is_empty()
            || engine::resolve_device(&rows, &device).is_ok_and(|(d, _)| {
                cfg.get("OBJECTIVE").and_then(|v| core::Objective::parse(v))
                    .is_some_and(|mode| mode.supported_on(&d.flow))
            })) {
            objective = cfg.get("OBJECTIVE").cloned();
        }
        if device.is_empty() {
            device = cfg.get("DEVICE").cloned().unwrap_or_default();
            if package.is_empty() {
                package = cfg.get("PACKAGE").cloned().unwrap_or_default();
            }
        }
        if top.is_empty() {
            top = cfg.get("TOP").cloned().unwrap_or_default();
        }
        if target.is_none() {
            if let Some(raw) = cfg.get("FREQ").map(|s| s.trim()).filter(|s| !s.is_empty()) {
                match raw.parse::<f64>() {
                    Ok(f) if f.is_finite() && f > 0.0 && f < 10_000.0 => target = Some(f),
                    _ => die(
                        EXIT_REFUSED,
                        &format!("design.cfg FREQ '{}' must be a positive frequency in MHz", raw),
                    ),
                }
            }
        }
        (Some(ddir), Vec::new())
    } else {
        let mut cf = Vec::new();
        let mut seen = std::collections::HashSet::new();
        for p in &a.positional {
            let pb = PathBuf::from(p);
            if pb.is_dir() {
                usage_error("build", &format!("{} is a directory: give one design directory, or files", p));
            }
            let ext = pb.extension().map(|e| e.to_string_lossy().to_lowercase()).unwrap_or_default();
            if !matches!(ext.as_str(), "v" | "sv" | "vh" | "svh" | "vhd" | "vhdl" | "pcf" | "lpf" | "pdc" | "sdc" | "xdc" | "cst" | "ccf" | "qsf") {
                die(
                    EXIT_REFUSED,
                    &format!("{}: expected a Verilog/VHDL source, header or constraint file (.pcf .lpf .pdc .sdc .xdc .cst .ccf .qsf)", p),
                );
            }
            let named = read_named(&pb);
            if !seen.insert(named.0.to_ascii_lowercase()) {
                die(
                    EXIT_REFUSED,
                    &format!("duplicate input file name '{}': each file must have a unique basename", named.0),
                );
            }
            cf.push(named);
        }
        if device.is_empty() {
            usage_error("build", "--device is required with files (`fpgaflow devices` lists them)");
        }
        (None, cf)
    };
    let mut extra_constraints = Vec::new();
    for c in &extra_cons {
        let pb = Path::new(c);
        let ext = pb.extension().map(|e| e.to_string_lossy().to_lowercase()).unwrap_or_default();
        if !matches!(ext.as_str(), "pcf" | "lpf" | "pdc" | "sdc" | "xdc" | "cst" | "ccf" | "qsf") {
            die(
                EXIT_REFUSED,
                &format!("{}: expected a constraint file (.pcf .lpf .pdc .sdc .xdc .cst .ccf .qsf)", c),
            );
        }
        extra_constraints.push(read_named(pb));
    }
    let scope = a.flag("--scope").then(|| match &design_dir {
        Some(dir) if extra_constraints.is_empty() => Settings::load(dir).unwrap_or_else(|e| die(EXIT_REFUSED, &e)),
        _ => usage_error("build", "--scope needs a project directory, without --constraints"),
    });
    let req = BuildRequest {
        force_rebuild: a.flag("--rebuild"),
        root: root.clone(),
        wsl_distro: None,
        design_dir,
        custom_files,
        extra_constraints,
        device,
        package,
        top,
        freq: target.unwrap_or(50.0),
        objective: core::Objective::parse(objective.as_deref().unwrap_or("performance"))
            .unwrap_or_else(|| usage_error("build", "choose --objective performance, balanced, minimum-area, automatic or fast-build")),
        effort,
        seeds: seeds.unwrap_or(0),
        route_top: None,
        sim: "auto".into(),
        auto_pins: a.flag("--auto-pins"),
        allow_unconstrained: a.flag("--allow-unconstrained"),
        no_check: a.flag("--no-check"),
        no_formal: a.flag("--no-formal"),
        scope,
        no_program: a.flag("--no-program"),
        compiler: a.value("--cc").map(PathBuf::from),
    };
    let quiet = a.flag("--quiet");
    let out = a.value("--out").map(Path::new);
    #[cfg(windows)]
    let prior_export = out.filter(|_| {
        !req.force_rebuild && !req.no_check && !req.no_formal && env::var_os("FPGAFLOW_NO_CACHE").is_none()
    });
    let (tx, rx) = mpsc::channel();
    let cancel = Arc::new(AtomicBool::new(false));
    let slot = Arc::new(Mutex::new(None));
    let worker = std::thread::spawn(move || {
        engine::run_native_build(&tc, &rows, req, tx, || {}, cancel, slot);
    });
    #[cfg(windows)]
    if let Some(path) = prior_export {
        engine::prepare_existing_export(path);
    }
    let mut exit_rc = EXIT_REFUSED;
    let mut report: Option<BuildReport> = None;
    while let Ok(ev) = rx.recv() {
        match ev {
            BuildEvent::Log(l) => {
                if !quiet || l.starts_with("Error:") {
                    println!("{}", l);
                }
            }
            BuildEvent::Stage(_) | BuildEvent::Progress(_) => {}
            BuildEvent::Done(rc, rep) => {
                exit_rc = rc;
                report = rep;
                break;
            }
        }
    }
    let _ = worker.join();
    if let Some(rep) = report {
        if let Some(path) = out {
            exit_rc = export_results(&rep, path, exit_rc);
        }
        print_summary(&rep);
    }
    exit_rc
}

fn read_named(p: &Path) -> (String, String) {
    let name = p.file_name().unwrap_or_default().to_string_lossy().to_string();
    match fs::read(p) {
        Ok(b) => (name, String::from_utf8_lossy(&b).into_owned()),
        Err(e) => die(EXIT_REFUSED, &format!("cannot read {}: {}", p.display(), e)),
    }
}

fn export_results(rep: &BuildReport, out: &Path, status: i32) -> i32 {
    match engine::copy_build_outputs(rep, out) {
        Ok(n) => println!("Exported {} files to {}", n, out.display()),
        Err(e) => {
            eprintln!("fpgaflow: cannot copy the results to {}: {}", out.display(), e);
            // Preserve a more specific verification or timing failure.
            if status == EXIT_OK {
                return core::EXIT_BUILD_FAILED;
            }
        }
    }
    status
}

fn print_summary(rep: &BuildReport) {
    let mut rows: Vec<(&str, String)> = Vec::new();
    let pkg = if rep.package.is_empty() { String::new() } else { format!(", {}", rep.package) };
    let part = if !rep.part.is_empty() && rep.part != rep.device { format!(", part {}", rep.part) } else { String::new() };
    rows.push(("Device", format!("{}{}{}", rep.device, pkg, part)));
    if let Some(search) = &rep.optimization {
        rows.push(("Objective", search.summary()));
    }
    if rep.build_ok {
        let timing = match rep.timing_state.as_str() {
            "met" => format!("{:.2} MHz (target {:.2} MHz): met", rep.fmax, rep.target_mhz),
            "hold violation" => format!("HOLD VIOLATION (setup estimate {:.2} MHz)", rep.fmax),
            "missed" => format!("{:.2} MHz (target {:.2} MHz): MISSED", rep.fmax, rep.target_mhz),
            "no clock" => "no clocked path".into(),
            _ => "not run".into(),
        };
        rows.push(("Timing", timing));
        if !rep.utilization.is_empty() {
            let u: Vec<String> = rep
                .utilization
                .iter()
                .take(4)
                .map(|u| format!("{} {}/{} ({})", u.name, u.used, u.total, u.percentage_label()))
                .collect();
            rows.push(("Utilization", u.join(", ")));
        }
        rows.push(("Simulation", state_text(&rep.check_state, &rep.check_line)));
        rows.push(("Formal", state_text(&rep.formal_state, &rep.formal_line)));
        rows.push((
            "Bitstream",
            rep.bitstream.as_ref().map(|p| p.display().to_string()).unwrap_or_else(|| "none".into()),
        ));
    }
    if let Some(scope) = &rep.scope {
        rows.push(("Analyzer", format!("attached, probe map {}", scope.map.display())));
        if !scope.taken.is_empty() {
            rows.push(("", format!("uses the pins of {}", scope.taken.join(", "))));
        }
        rows.extend(scope.warnings.iter().map(|w| ("", format!("warning: {w}"))));
    }
    if let Some(program) = &rep.program {
        rows.push(("Program", match program.as_str() {
            "current" => "compiled from the current source".into(),
            "older source" => "older than the C source".into(),
            _ => "none, it only waits".into(),
        }));
    }
    rows.push(("Build dir", rep.out_dir.display().to_string()));
    if rep.reused {
        rows.push(("Reuse", "Restored verified build".into()));
    } else if rep.implementation_reused {
        rows.push(("Seeds", rep.routing_summary()));
        rows.push(("Reuse", "Routes, bitstream and formal proof. RTL simulation checked separately.".into()));
    } else if !rep.reused_seeds.is_empty() {
        rows.push(("Seeds", rep.routing_summary()));
        let what = if rep.verification_reused { "Synthesis, winning route and checks" } else { "Synthesis and prior seed results" };
        rows.push(("Reuse", what.into()));
    } else if rep.synthesis_reused {
        rows.push(("Reuse", "Synthesized netlist only".into()));
    }
    rows.push(("Elapsed", format!("{:.3} s", rep.elapsed_s)));
    let verdict = match rep.verdict() {
        Verdict::Verified => "Verified".to_string(),
        v => format!("{} ({})", v.label(), rep.verdict_reasons().join("; ")),
    };
    rows.push(("Verdict", verdict));
    println!();
    println!("Summary");
    for (k, v) in rows {
        println!("  {:<12} {}", k, v);
    }
    if !rep.unverified_gowin_models.is_empty() {
        println!("\nUnverified timing models on this route. None sets a safe clock for this part.");
        println!("{}", rep.gowin_model_guidance());
        println!("  Table     Model MHz    Path ns   Cells ns   Routing ns   Hypothesis");
        for row in &rep.unverified_gowin_models {
            println!("  {:<8}  {:>9.2}  {:>9.3}  {:>9.3}  {:>11.3}   {}",
                     row.model, row.model_mhz, row.path_ns, row.cells_ns, row.routing_ns,
                     row.hypothesis.as_deref().unwrap_or("-"));
        }
        if rep.unverified_gowin_models.iter().all(|row| row.checks.is_some()) {
            println!("  Unverified slack at {:.3} MHz (50% duty cycle). Hold covers same-edge registers only.", rep.target_mhz);
            println!("  Table      Setup ns    Hold ns   Hold endpoint");
            let signed = |ns: Option<f64>| ns.map(|v| format!("{v:+.3}")).unwrap_or_else(|| "-".into());
            for row in &rep.unverified_gowin_models {
                if let Some(checks) = &row.checks {
                    println!("  {:<8}  {:>9}  {:>9}   {}", row.model,
                             signed(checks.setup_slack_ns(rep.target_mhz)), signed(checks.hold_slack_ns),
                             checks.hold_endpoint.as_deref().unwrap_or("-"));
                }
            }
        }
        for row in &rep.unverified_gowin_models {
            if let Some(step) = row.critical_path.as_ref().and_then(|p| p.longest_step()) {
                println!("  Table {} longest step  {:.3} ns {}  {} -> {}{}",
                         row.model, step.delay_ns, step.kind, step.from, step.to,
                         step.net.as_ref().map(|net| format!("  net {net}")).unwrap_or_default());
            }
        }
        if rep.unverified_gowin_models.iter().any(|m| m.critical_path.is_some()) {
            println!("  See unverified_gowin_models in flow.json for every path step.");
        }
    }
    if !rep.notes.is_empty() {
        println!("Notes");
        for n in &rep.notes {
            println!("  - {}", n);
        }
    }
}

fn state_text(state: &str, line: &str) -> String {
    let detail = line
        .trim_start_matches("Simulation: ")
        .trim_start_matches("Formal: ")
        .to_string();
    match state {
        "pass" => format!("pass: {}", detail),
        "fail" => format!("FAIL: {}", detail),
        "unproven" => detail,
        _ if detail.is_empty() => "not run".into(),
        _ if detail.starts_with("not run") => detail,
        _ => format!("not run: {}", detail),
    }
}

// ---------------------------------------------------------------------------- sim

fn cmd_sim(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{}", SIM_HELP);
        return EXIT_OK;
    }
    let a = parse_args(
        rest,
        &["--tb", "--top-tb", "--stop", "--post", "--vcd", "--timeout"],
        &["--vhdl"],
        &[],
    )
    .unwrap_or_else(|e| usage_error("sim", &e));
    let timeout: u64 = parse_num(&a, "--timeout").unwrap_or_else(|e| usage_error("sim", &e)).unwrap_or(600);
    // The simulator runs in a folder of its own.
    let full = |name: &str| a.value(name).map(|p| std::path::absolute(p).unwrap_or_else(|_| p.into()));
    let post = full("--post");
    if a.positional.is_empty() && post.is_none() {
        usage_error("sim", "give a design directory or source files");
    }
    if let Some(ref p) = post {
        if !p.join("post_pnr.v").is_file() {
            die(EXIT_REFUSED, &format!("{} has no post-route netlist (post_pnr.v): build first", p.display()));
        }
    }
    let root = repo_root();
    let tc = toolchain(&root);
    let mut vhdl = a.flag("--vhdl");
    let mut design_dir: Option<PathBuf> = None;
    let mut files = Vec::new();
    for p in &a.positional {
        let pb = PathBuf::from(p);
        if pb.is_dir() {
            design_dir = Some(pb.clone());
            let mut entries: Vec<PathBuf> = fs::read_dir(&pb)
                .map(|rd| rd.flatten().map(|e| e.path()).filter(|x| x.is_file()).collect())
                .unwrap_or_default();
            entries.sort();
            for fp in entries {
                let low = fp.to_string_lossy().to_lowercase();
                if low.ends_with(".vhd") || low.ends_with(".vhdl") {
                    vhdl = true;
                    files.push(read_named(&fp));
                } else if low.ends_with(".v") || low.ends_with(".sv") || low.ends_with(".vh") {
                    files.push(read_named(&fp));
                }
            }
        } else if pb.is_file() {
            let low = p.to_lowercase();
            if low.ends_with(".vhd") || low.ends_with(".vhdl") {
                vhdl = true;
            }
            files.push(read_named(&pb));
        } else {
            die(EXIT_REFUSED, &format!("no such file or directory: {}", p));
        }
    }
    let custom_tb = full("--tb");
    if let Some(ref tb) = custom_tb {
        if !tb.is_file() {
            die(EXIT_REFUSED, &format!("no testbench {}", tb.display()));
        }
    }
    let mode = if vhdl {
        SimMode::Vhdl
    } else if post.is_some() {
        SimMode::PostPnr
    } else {
        SimMode::Rtl
    };
    let req = SimRequest {
        compiler: None,
        root,
        wsl_distro: None,
        mode,
        design_dir,
        build_dir: post,
        files,
        custom_tb,
        vhdl_top_tb: a.value("--top-tb").unwrap_or("").to_string(),
        vhdl_stop_time: a.value("--stop").unwrap_or("10us").to_string(),
        cancel: Arc::new(AtomicBool::new(false)),
        max_seconds: timeout,
    };
    let vcd_out = a.value("--vcd").map(PathBuf::from);
    let (tx, rx) = mpsc::channel();
    let worker = std::thread::spawn(move || engine::run_native_sim(&tc, req, tx, || {}));
    let mut exit_rc = EXIT_FAILED;
    let mut self_check = false;
    while let Ok(ev) = rx.recv() {
        match ev {
            SimEvent::Log(l) => println!("{}", l),
            SimEvent::SelfCheck(b) => self_check = b,
            SimEvent::Done(rc, vcd) => {
                if let Some(vp) = vcd {
                    match vcd_out {
                        Some(ref dst) => match fs::copy(&vp, dst) {
                            Ok(_) => println!("Waveform: {}", dst.display()),
                            Err(e) => eprintln!("fpgaflow: cannot write {}: {}", dst.display(), e),
                        },
                        None => println!("Waveform: {}", vp.display()),
                    }
                }
                exit_rc = match rc {
                    0 => EXIT_OK,
                    EXIT_REFUSED => EXIT_REFUSED,
                    _ => EXIT_FAILED,
                };
                break;
            }
        }
    }
    let _ = worker.join();
    if exit_rc == EXIT_OK && !self_check {
        println!("Note: the generated testbench has no expected values; this shows the design simulates, not that it is correct.");
    }
    exit_rc
}

// ---------------------------------------------------------------------------- lint

fn cmd_lint(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{}", LINT_HELP);
        return EXIT_OK;
    }
    let a = parse_args(rest, &[], &[], &[]).unwrap_or_else(|e| usage_error("lint", &e));
    if a.positional.is_empty() {
        usage_error("lint", "give one or more HDL files");
    }
    let root = repo_root();
    let tc = toolchain(&root);
    let mut files = Vec::new();
    for p in &a.positional {
        let pb = Path::new(p);
        if !pb.is_file() {
            die(EXIT_REFUSED, &format!("no such file: {}", p));
        }
        files.push(read_named(pb));
    }
    let report = engine::run_native_lint(&tc, &root, files);
    for d in &report.diagnostics {
        println!(
            "{}:{}:{}: {}: {}",
            d.file,
            d.line,
            d.col,
            if d.is_error { "error" } else { "warning" },
            d.message
        );
    }
    println!("{}", report.summary);
    if !report.passed {
        EXIT_FAILED
    } else {
        EXIT_OK
    }
}

// ---------------------------------------------------------------------------- constraints

fn cmd_constraints(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{}", CONSTRAINTS_HELP);
        return EXIT_OK;
    }
    let a = parse_args(rest, &["--to", "--from", "--out"], &[], &[("-o", "--out")])
        .unwrap_or_else(|e| usage_error("constraints", &e));
    if a.positional.len() != 1 {
        usage_error("constraints", "give exactly one constraint file");
    }
    let Some(to) = a.value("--to") else {
        usage_error("constraints", "--to is required (pcf, lpf, pdc, sdc, xdc, cst, ccf or qsf)");
    };
    let file = PathBuf::from(&a.positional[0]);
    let from = a
        .value("--from")
        .map(|s| s.to_string())
        .or_else(|| file.extension().map(|e| e.to_string_lossy().to_lowercase()))
        .unwrap_or_default();
    let text = fs::read_to_string(&file).unwrap_or_else(|e| die(EXIT_REFUSED, &format!("cannot read {}: {}", file.display(), e)));
    let (ok, out, log) = engine::native_translate_constraints(&from, to, &text);
    if !ok {
        die(EXIT_REFUSED, &log);
    }
    eprintln!("{}", log);
    match a.value("--out") {
        Some(o) => {
            if let Err(e) = fs::write(o, &out) {
                die(EXIT_REFUSED, &format!("cannot write {}: {}", o, e));
            }
            eprintln!("Written: {}", o);
        }
        None => print!("{}", out),
    }
    EXIT_OK
}

// ---------------------------------------------------------------------------- devices

fn device_args(rest: &[String]) -> Result<Args, String> {
    // Only the devices subcommand accepts an optional value on --pins.
    let mut args = rest.to_vec();
    for (i, arg) in rest.iter().enumerate() {
        if arg == "--" { break; }
        if arg == "--pins" && rest.get(i + 1).is_none_or(|s| s.starts_with("--")) {
            args[i] = "--pins=".into();
        }
    }
    let a = parse_args(&args, &["--family", "--device", "--status", "--pins"], &["--long"], &[])?;
    if a.all("--pins").len() > 1 {
        return Err("Specify --pins only once".into());
    }
    Ok(a)
}

fn pin_package<'a>(pkg: &'a str, part: Option<&'a engine::CatalogPart>) -> Result<&'a str, String> {
    match part {
        Some(p) if pkg.is_empty() || p.package.eq_ignore_ascii_case(pkg) => Ok(&p.package),
        Some(p) => Err(format!("{} uses package {}, which conflicts with {pkg}", p.code, p.package)),
        None if pkg.is_empty() => Err("Supply --pins PACKAGE or a full part number".into()),
        None => Ok(pkg),
    }
}

fn cmd_devices(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{}", DEVICES_HELP);
        return EXIT_OK;
    }
    let a = device_args(rest)
        .unwrap_or_else(|e| usage_error("devices", &e));
    if !a.positional.is_empty() {
        usage_error("devices", &format!("unexpected argument '{}' (use --family or --device)", a.positional[0]));
    }
    let root = repo_root();
    let rows = devices(&root);
    if a.value("--pins").is_some() && a.value("--device").is_none() {
        usage_error("devices", "--pins requires --device MODEL or --device PART");
    }
    if let Some(name) = a.value("--device") {
        let (d, rest) = engine::resolve_device(&rows, name).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
        let part = engine::catalog_part(d, &rest).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
        let lookup_only = part.as_ref().is_some_and(|p| !p.buildable);
        let reason = "Pin lookup only. The router has no verified timing table for this grade.";
        if let Some(pkg) = a.value("--pins") {
            if (!core::is_series7(&d.flow) && !matches!(d.flow.as_str(), "gowin" | "cyclonev")) || a.value("--status").is_some()
                || a.value("--family").is_some() || a.flag("--long")
            {
                usage_error("devices", "Use --device and --pins with a Xilinx 7-series, Gowin or Cyclone V part");
            }
            let pkg = if d.flow == "cyclonev" && pkg.is_empty() {
                d.packages.first().map(String::as_str).unwrap_or_default()
            } else {
                pin_package(pkg, part.as_ref()).unwrap_or_else(|e| usage_error("devices", &e))
            };
            let pins = engine::catalog_pins(d, pkg).unwrap_or_else(|e| die(EXIT_REFUSED, &e));
            if part.as_ref().is_some_and(|p| p.untimed) {
                eprintln!("{name}  Untimed build. No verified delay table for this grade.");
            } else if lookup_only {
                eprintln!("{name}  {reason}");
            } else if d.status == "blocked" {
                eprintln!("{} is available for pin lookup only. {}", d.device, d.blocked_on);
            }
            if let Some((grades, missing)) = core::series7_package(&d.device, pkg) {
                if grades.is_empty() && d.status != "blocked" {
                    eprintln!("Pin reference only. The installed routing database lacks this package.");
                }
                if !missing.is_empty() {
                    eprintln!("Pins requiring the LogicRook router and --extended-pins database: {missing}");
                }
            }
            print!("{pins}");
            return EXIT_OK;
        }
        let mut d = d.clone();
        if let Some(p) = &part {
            d.packages = vec![p.package.clone()];
            if p.untimed {
                d.timer = "no".into();
                d.timing_source = "No verified delay table for this grade".into();
            } else if lookup_only {
                d.status = "blocked".into();
                for state in [&mut d.build, &mut d.check, &mut d.formal, &mut d.timer] {
                    *state = "no".into();
                }
                d.timing_source.clear();
                d.blocked_on = reason.into();
            }
        }
        let dash = |s: &str| if s.is_empty() { "-".to_string() } else { s.to_string() };
        for (k, v) in [
            ("family", d.family.clone()),
            ("device", d.device.clone()),
            ("aliases", d.aliases.join(",")),
            ("flow", d.flow.clone()),
            ("packages", d.packages.join(",")),
            ("status", d.status.clone()),
            ("build", d.build.clone()),
            ("check", d.check.clone()),
            ("formal", d.formal.clone()),
            ("timer", d.timer.clone()),
            ("timing_source", d.timing_source.clone()),
            ("blocked_on", d.blocked_on.clone()),
            ("limits", d.limits.clone()),
            ("evidence", d.evidence.clone()),
        ] {
            println!("{:<14} {}", k, dash(&v));
        }
        if let Some(pass) = engine::synthesis::mapper(&d) {
            println!("{:<14} {}", "synthesis", pass);
        }
        if let Some(tool) = engine::vendor::Backend::native_for_device(&d) {
            println!("{:<14} {} (.{}), use 'build --native'", "native", tool.name(), tool.constraints());
            println!("{:<14} {}", "exact parts", engine::vendor::Backend::native_codes(&d).join(", "));
            println!("{:<14} {} See {}", "scope", tool.scope(), tool.evidence());
        }
        if let Some(tool) = engine::vendor::Backend::for_device(&d) {
            println!("{:<14} {} (.{}), see 'fpgaflow help bitstream'", "bitstream", tool.name(), tool.constraints());
        }
        if let Some(p) = part {
            let label = if p.untimed { "untimed" } else if p.buildable { "order code" } else { "pin map only" };
            println!("{:<14} {}  {}  {}", label, p.code, p.package, p.speed);
        } else if d.flow == "gowin" {
            for p in engine::gowin::parts().filter(|p|p.model==d.device) {
                let status = if p.untimed() { "untimed" } else if p.supported() { "order code" } else { "pin map only" };
                println!("{:<14} {}:{}  {}  {}", status, p.model, p.code, p.package, p.speed);
            }
        } else if engine::lattice_parts::supports(&d.flow) {
            for package in &d.packages {
                for code in engine::lattice_parts::codes(&d, package) {
                    println!("{:<14} {}  {}", "order code", code, package);
                }
            }
        }
        return EXIT_OK;
    }
    let mut sel: Vec<&DeviceRow> = rows.iter().collect();
    if let Some(f) = a.value("--family") {
        let fl = f.to_lowercase();
        sel.retain(|d| d.family.to_lowercase().contains(&fl) || d.flow.to_lowercase() == fl);
        if sel.is_empty() {
            let mut fams: Vec<&str> = rows.iter().map(|d| d.family.as_str()).collect();
            fams.dedup();
            die(EXIT_REFUSED, &format!("no family matches '{}'; families: {}", f, fams.join(", ")));
        }
    }
    if let Some(s) = a.value("--status") {
        if !matches!(s, "native" | "checked" | "check-only" | "build-only" | "external" | "synth-only" | "untried" | "blocked") {
            usage_error("devices", "--status must be native, checked, check-only, build-only, external, synth-only, untried or blocked");
        }
        sel.retain(|d| if s == "native" { engine::vendor::Backend::native_for_device(d).is_some() } else { d.status == s });
    }
    let long = a.flag("--long");
    let w = |f: &dyn Fn(&DeviceRow) -> usize| sel.iter().map(|d| f(d)).max().unwrap_or(0);
    let (wf, wd, ws) = (
        w(&|d| d.family.len()).max(6),
        w(&|d| d.device.len()).max(6),
        w(&|d| d.status.len()).max(6),
    );
    println!(
        "{:<wf$}  {:<wd$}  {:<ws$}  build check formal timer  packages / synthesis / blocked on",
        "family", "device", "status"
    );
    let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
    for d in &sel {
        let native = a.value("--status") == Some("native") || d.flow == "open";
        let status = if native { "native" } else { d.status.as_str() };
        let mut tail = if native {
            let driver = engine::vendor::Backend::native_for_device(d).unwrap();
            let codes = engine::vendor::Backend::native_codes(d);
            if long { format!("{} (.{}), {}", driver.name(), driver.constraints(), codes.join(", ")) }
            else { format!("{} (.{}), {} exact parts", driver.name(), driver.constraints(), codes.len()) }
        } else if d.status == "blocked" {
            format!("BLOCKED: {}", d.blocked_on)
        } else if let Some(tool) = engine::vendor::Backend::for_device(d) {
            let status = if tool == engine::vendor::Backend::Quartus { "sample builds" } else { "experimental" };
            format!("{} (.{}), {status}", tool.name(), tool.constraints())
        } else if d.flow == "synth" {
            engine::synthesis::mapper(d).unwrap_or_default()
        } else {
            d.packages.join(",")
        };
        if !long && tail.chars().count() > 70 {
            tail = tail.chars().take(67).collect::<String>() + "...";
        }
        println!(
            "{:<wf$}  {:<wd$}  {:<ws$}  {:<5} {:<5} {:<6} {:<5}  {}",
            d.family, d.device, status, if native { "yes" } else { d.build.as_str() }, d.check, d.formal, d.timer, tail
        );
        *counts.entry(status).or_default() += 1;
    }
    println!(
        "{} rows: {}. `fpgaflow devices --device X` shows one in full.",
        sel.len(),
        counts.iter().map(|(k, v)| format!("{} {}", v, k)).collect::<Vec<_>>().join(", ")
    );
    EXIT_OK
}

// ---------------------------------------------------------------------------- db

fn cmd_db(rest: &[String]) -> i32 {
    use fpgaflow_studio::chipdb::{self, Family, Location, Phase};
    if wants_help(rest) {
        print!("{}", DB_HELP);
        return EXIT_OK;
    }
    let a = parse_args(rest, &["--file"], &[], &[]).unwrap_or_else(|e| usage_error("db", &e));
    let sub = a.positional.first().map(|s| s.as_str()).unwrap_or("list");
    let names = &a.positional[a.positional.len().min(1)..];
    let bundled = NativeToolchain::detect(&repo_root()).map(|tc| tc.share_dir);
    let families = |names: &[String]| -> Vec<Family> {
        if names.is_empty() {
            usage_error("db", "name a family: ice40, ecp5, machxo, nexus or all");
        }
        if names.iter().any(|n| n == "all") {
            return Family::ALL.to_vec();
        }
        names
            .iter()
            .map(|n| {
                Family::parse(n).unwrap_or_else(|| usage_error("db", &format!("unknown family '{n}' (ice40, ecp5, machxo, nexus)")))
            })
            .collect()
    };
    let require_db_dir = || chipdb::packs_dir().unwrap_or_else(|e| die(EXIT_REFUSED, &e));
    match sub {
        "list" => {
            if std::env::var_os("FPGAFLOW_DB_DIR").is_some_and(|v| !v.is_empty()) {
                let _ = require_db_dir();
            }
            for fam in Family::ALL {
                let (st, at) = match chipdb::locate(bundled.as_deref(), fam) {
                    Some(Location::Bundled(p)) => ("bundled", p.display().to_string()),
                    Some(Location::Pack(p)) => ("installed", p.display().to_string()),
                    None => ("not installed", format!("fpgaflow db install {}", fam.id())),
                };
                println!("  {:<14} {:<14} {}", fam.label(), st, at);
            }
            EXIT_OK
        }
        "path" => {
            let dest = require_db_dir();
            println!("{}", dest.display());
            EXIT_OK
        }
        "install" => {
            let dest = require_db_dir();
            if let Some(file) = a.value("--file") {
                if !names.is_empty() {
                    usage_error("db", "give either families or --file, not both");
                }
                return match chipdb::install_archive(Path::new(file), &dest, None) {
                    Ok(fam) => {
                        println!("Installed the {} chip database in {}", fam.label(), dest.display());
                        EXIT_OK
                    }
                    Err(e) => die(EXIT_FAILED, &e),
                };
            }
            let cancel = AtomicBool::new(false);
            for fam in families(names) {
                if let Some(Location::Bundled(_)) = chipdb::locate(bundled.as_deref(), fam) {
                    println!("{}: bundled with this installation, nothing to do", fam.label());
                    continue;
                }
                let mut last_step = u64::MAX;
                let mut progress = |ph: Phase| match ph {
                    Phase::Downloading(done, total) if total > 0 => {
                        let pct = (done * 100 / total).min(100);
                        if pct / 10 != last_step {
                            last_step = pct / 10;
                            println!("{}: downloading {}% of {}", fam.label(), pct, chipdb::fmt_size(total));
                        }
                    }
                    Phase::Downloading(..) => {}
                    Phase::Verifying => println!("{}: checking SHA-256", fam.label()),
                    Phase::Installing => println!("{}: installing", fam.label()),
                };
                match chipdb::install_download(fam, &dest, &cancel, &mut progress) {
                    Ok(()) => println!("Installed the {} chip database in {}", fam.label(), dest.display()),
                    Err(e) => die(EXIT_FAILED, &format!("{}: {}", fam.label(), e)),
                }
            }
            EXIT_OK
        }
        "remove" => {
            let dest = require_db_dir();
            for fam in families(names) {
                if !chipdb::present_in(&dest, fam, false) {
                    let why = if matches!(chipdb::locate(bundled.as_deref(), fam), Some(Location::Bundled(_))) {
                        "it is bundled with this installation"
                    } else {
                        "it is not installed"
                    };
                    println!("{}: nothing to remove ({why})", fam.label());
                    continue;
                }
                match chipdb::remove(&dest, fam) {
                    Ok(()) => println!("Removed the {} chip database", fam.label()),
                    Err(e) => die(EXIT_FAILED, &e),
                }
            }
            EXIT_OK
        }
        other => usage_error("db", &format!("unknown action '{other}' (list, install, remove, path)")),
    }
}

// ---------------------------------------------------------------------------- pack

#[derive(Debug, PartialEq, Eq)]
enum PackCmd {
    List,
    Status(Option<fpgaflow_studio::packs::PackId>),
    InstallDownload(Vec<fpgaflow_studio::packs::PackId>),
    InstallFile {
        id: Option<fpgaflow_studio::packs::PackId>,
        file: PathBuf,
    },
    Link {
        pack: fpgaflow_studio::packs::ToolPack,
        dir: PathBuf,
    },
    Unlink(fpgaflow_studio::packs::ToolPack),
    Remove(Vec<fpgaflow_studio::packs::PackId>),
    Dir,
}

fn parse_pack_cmd(rest: &[String]) -> Result<PackCmd, String> {
    use fpgaflow_studio::chipdb::Family;
    use fpgaflow_studio::packs::PackId;

    let a = parse_args(rest, &["--file"], &[], &[])?;
    let sub = a.positional.first().map(|s| s.as_str()).unwrap_or("list");
    let args = &a.positional[a.positional.len().min(1)..];
    let file_opt = a.value("--file");
    if sub != "install" && file_opt.is_some() {
        return Err(format!("--file is only valid with 'pack install', not '{sub}'"));
    }
    let parse_id = |s: &str| -> Result<PackId, String> {
        PackId::parse(s).ok_or_else(|| {
            format!(
                "unknown pack '{s}' (core: ice40, ecp5, machxo, nexus; optional: openxc7, gowin, cyclonev, gatemate, simulators, programmer, riscv)"
            )
        })
    };
    match sub {
        "list" => {
            if !args.is_empty() {
                return Err("list takes no extra arguments".into());
            }
            Ok(PackCmd::List)
        }
        "status" => match args {
            [] => Ok(PackCmd::Status(None)),
            [id] => Ok(PackCmd::Status(Some(parse_id(id)?))),
            _ => Err("status takes at most one pack ID".into()),
        },
        "dir" | "path" => {
            if !args.is_empty() {
                return Err("dir takes no extra arguments".into());
            }
            Ok(PackCmd::Dir)
        }
        "install" => {
            if let Some(file) = file_opt {
                return match args {
                    [] => Ok(PackCmd::InstallFile {
                        id: None,
                        file: PathBuf::from(file),
                    }),
                    [id] => Ok(PackCmd::InstallFile {
                        id: Some(parse_id(id)?),
                        file: PathBuf::from(file),
                    }),
                    _ => Err("give at most one pack ID with --file".into()),
                };
            }
            if args.is_empty() {
                return Err("name one or more packs to install, or pass --file ARCHIVE.tar.gz".into());
            }
            let mut ids = Vec::new();
            for name in args {
                if name.eq_ignore_ascii_case("all") {
                    for f in Family::ALL {
                        let pid = PackId::Database(f);
                        if !ids.contains(&pid) {
                            ids.push(pid);
                        }
                    }
                } else {
                    let pid = parse_id(name)?;
                    if !ids.contains(&pid) {
                        ids.push(pid);
                    }
                }
            }
            Ok(PackCmd::InstallDownload(ids))
        }
        "link" => match args {
            [id, dir] => match parse_id(id)? {
                PackId::Tool(pack) => Ok(PackCmd::Link {
                    pack,
                    dir: PathBuf::from(dir),
                }),
                PackId::Database(fam) => Err(format!(
                    "'{}' is a Lattice chip database, not a linkable tool pack. Use 'fpgaflow db install {}' or set FPGAFLOW_DB_DIR.",
                    fam.id(),
                    fam.id()
                )),
            },
            _ => Err("usage: fpgaflow pack link <id> <dir>".into()),
        },
        "unlink" => match args {
            [id] => match parse_id(id)? {
                PackId::Tool(pack) => Ok(PackCmd::Unlink(pack)),
                PackId::Database(fam) => Err(format!(
                    "'{}' is a Lattice chip database. Use 'fpgaflow pack remove {}'.",
                    fam.id(),
                    fam.id()
                )),
            },
            _ => Err("usage: fpgaflow pack unlink <id>".into()),
        },
        "remove" => {
            if args.is_empty() {
                return Err("name one or more packs to remove".into());
            }
            let mut ids = Vec::new();
            for name in args {
                let pid = parse_id(name)?;
                if !ids.contains(&pid) {
                    ids.push(pid);
                }
            }
            Ok(PackCmd::Remove(ids))
        }
        other => Err(format!(
            "unknown action '{other}' (list, status, install, link, unlink, remove, dir)"
        )),
    }
}

fn cmd_pack(rest: &[String]) -> i32 {
    use fpgaflow_studio::chipdb::{self, Family, Location, Phase};
    use fpgaflow_studio::packs::{self, PackId, PackStatus, ToolPack};

    if wants_help(rest) {
        print!("{}", PACK_HELP);
        return EXIT_OK;
    }
    let cmd = parse_pack_cmd(rest).unwrap_or_else(|e| usage_error("pack", &e));
    let tc = NativeToolchain::detect(&repo_root());
    let bundled_share = tc.as_ref().map(|t| t.share_dir.as_path());
    let tc_root = tc.as_ref().map(|t| t.root.as_path());
    let require_db_dir = || chipdb::packs_dir().unwrap_or_else(|e| die(EXIT_REFUSED, &e));
    let require_tool_storage = || {
        let root = packs::trusted_packs_root().unwrap_or_else(|e| die(EXIT_REFUSED, &e));
        let reg = packs::trusted_registry_path().unwrap_or_else(|e| die(EXIT_REFUSED, &e));
        (root, reg)
    };

    let print_all = || {
        let db_heading = match chipdb::packs_dir() {
            Ok(p) => p.display().to_string(),
            Err(e) => format!("unavailable: {e}"),
        };
        println!("Lattice chip databases ({db_heading}):");
        for fam in Family::ALL {
            let (st, at) = match chipdb::locate(bundled_share, fam) {
                Some(Location::Bundled(p)) => ("bundled", p.display().to_string()),
                Some(Location::Pack(p)) => ("installed", p.display().to_string()),
                None => ("not installed", format!("fpgaflow pack install {}", fam.id())),
            };
            println!("  {:<12} {:<31} {:<14} {}", fam.id(), fam.label(), st, at);
        }
        println!();
        let packs_heading = match packs::trusted_packs_root() {
            Ok(p) => p.display().to_string(),
            Err(e) => format!("unavailable: {e}"),
        };
        println!("Optional family & tool packs ({packs_heading}):");
        for pack in ToolPack::ALL {
            let status = packs::detect_status(pack, tc_root);
            let st_label = match &status {
                PackStatus::EnvVar { .. } => "env",
                PackStatus::Bundled(_) => "bundled",
                PackStatus::Installed(_) => "installed",
                PackStatus::Linked(_) => "linked",
                PackStatus::OnPath(_) => "on PATH",
                PackStatus::NotInstalled => "not installed",
            };
            let where_str = match &status {
                PackStatus::NotInstalled => format!("fpgaflow pack link {} <dir>", pack.id()),
                _ => status.detail(),
            };
            println!("  {:<12} {:<31} {:<14} {}", pack.id(), pack.label(), st_label, where_str);
        }
    };

    match cmd {
        PackCmd::List | PackCmd::Status(None) => {
            print_all();
            EXIT_OK
        }
        PackCmd::Status(Some(PackId::Database(fam))) => {
            let loc = chipdb::locate(bundled_share, fam);
            println!("pack:   {}", fam.id());
            println!("name:   {}", fam.label());
            println!("kind:   chip database");
            match &loc {
                Some(Location::Bundled(p)) => {
                    println!("status: bundled");
                    println!("path:   {}", p.display());
                    EXIT_OK
                }
                Some(Location::Pack(p)) => {
                    println!("status: installed");
                    println!("path:   {}", p.display());
                    EXIT_OK
                }
                None => {
                    println!("status: not installed");
                    println!("hint:   fpgaflow pack install {}", fam.id());
                    EXIT_FAILED
                }
            }
        }
        PackCmd::Status(Some(PackId::Tool(pack))) => {
            let st = packs::detect_status(pack, tc_root);
            println!("pack:   {}", pack.id());
            println!("name:   {}", pack.label());
            println!("kind:   optional tool pack");
            println!("env:    {}", pack.env_var());
            println!("status: {}", st.badge());
            if let Some(p) = st.path() {
                println!("path:   {}", p.display());
                EXIT_OK
            } else {
                println!("hint:   fpgaflow pack link {} <dir>", pack.id());
                EXIT_FAILED
            }
        }
        PackCmd::Dir => {
            let (root, _) = require_tool_storage();
            println!("{}", root.display());
            EXIT_OK
        }
        PackCmd::InstallFile { id, file } => match id {
            None => {
                let db_dest = require_db_dir();
                match chipdb::install_archive(&file, &db_dest, None) {
                    Ok(fam) => {
                        println!("Installed the {} chip database in {}", fam.label(), db_dest.display());
                        EXIT_OK
                    }
                    Err(e) => die(
                        EXIT_FAILED,
                        &format!("{e} (for optional tool packs, specify the pack ID: fpgaflow pack install <id> --file <archive>)"),
                    ),
                }
            }
            Some(PackId::Database(fam)) => {
                let db_dest = require_db_dir();
                match chipdb::install_archive(&file, &db_dest, Some(fam)) {
                    Ok(got) => {
                        println!("Installed the {} chip database in {}", got.label(), db_dest.display());
                        EXIT_OK
                    }
                    Err(e) => die(EXIT_FAILED, &e),
                }
            }
            Some(PackId::Tool(pack)) => {
                let (packs_root, reg_path) = require_tool_storage();
                match packs::install_archive_in(pack, &file, &packs_root, &reg_path) {
                    Ok(dest) => {
                        println!("Installed {} ({}) in {}", pack.label(), pack.id(), dest.display());
                        EXIT_OK
                    }
                    Err(e) => die(EXIT_FAILED, &e),
                }
            }
        },
        PackCmd::InstallDownload(ids) => {
            // Validate ALL applicable storage roots upfront before starting any download/mutation.
            let db_dest = ids
                .iter()
                .any(|p| matches!(p, PackId::Database(_)))
                .then(require_db_dir);
            let _tool_storage = ids
                .iter()
                .any(|p| matches!(p, PackId::Tool(_)))
                .then(require_tool_storage);
            let cancel = AtomicBool::new(false);
            for pid in ids {
                match pid {
                    PackId::Database(fam) => {
                        let db_dest = db_dest.as_ref().unwrap();
                        if let Some(Location::Bundled(_)) = chipdb::locate(bundled_share, fam) {
                            println!("{}: bundled with this installation, nothing to do", fam.label());
                            continue;
                        }
                        let mut last_step = u64::MAX;
                        let mut progress = |ph: Phase| match ph {
                            Phase::Downloading(done, total) if total > 0 => {
                                let pct = (done * 100 / total).min(100);
                                if pct / 10 != last_step {
                                    last_step = pct / 10;
                                    println!("{}: downloading {}% of {}", fam.label(), pct, chipdb::fmt_size(total));
                                }
                            }
                            Phase::Downloading(..) => {}
                            Phase::Verifying => println!("{}: checking SHA-256", fam.label()),
                            Phase::Installing => println!("{}: installing", fam.label()),
                        };
                        match chipdb::install_download(fam, db_dest, &cancel, &mut progress) {
                            Ok(()) => println!("Installed the {} chip database in {}", fam.label(), db_dest.display()),
                            Err(e) => die(EXIT_FAILED, &format!("{}: {}", fam.label(), e)),
                        }
                    }
                    PackId::Tool(pack) => {
                        let mut last_step = u64::MAX;
                        let mut progress = |ph: Phase| match ph {
                            Phase::Downloading(done, total) if total > 0 => {
                                let pct = (done * 100 / total).min(100);
                                if pct / 10 != last_step {
                                    last_step = pct / 10;
                                    println!("{}: downloading {}% of {}", pack.label(), pct, chipdb::fmt_size(total));
                                }
                            }
                            Phase::Downloading(..) => {}
                            Phase::Verifying => println!("{}: checking SHA-256", pack.label()),
                            Phase::Installing => println!("{}: installing", pack.label()),
                        };
                        match packs::install_download(pack, &cancel, &mut progress) {
                            Ok(dest) => println!("Installed {} ({}) in {}", pack.label(), pack.id(), dest.display()),
                            Err(e) => die(EXIT_FAILED, &format!("{}: {}", pack.label(), e)),
                        }
                    }
                }
            }
            EXIT_OK
        }
        PackCmd::Link { pack, dir } => {
            let (packs_root, reg_path) = require_tool_storage();
            match packs::link_in(pack, &dir, &packs_root, &reg_path) {
                Ok(canonical) => {
                    println!("Linked {} ({}) -> {}", pack.label(), pack.id(), canonical.display());
                    EXIT_OK
                }
                Err(e) => die(EXIT_FAILED, &e),
            }
        }
        PackCmd::Unlink(pack) => {
            let (_, reg_path) = require_tool_storage();
            match packs::unlink_in(pack, &reg_path) {
                Ok(true) => {
                    println!("Unlinked {} ({}) (local folder was not deleted)", pack.label(), pack.id());
                    EXIT_OK
                }
                Ok(false) => {
                    println!("{} ({}) is not linked", pack.label(), pack.id());
                    EXIT_OK
                }
                Err(e) => die(EXIT_FAILED, &e),
            }
        }
        PackCmd::Remove(ids) => {
            // Validate ALL applicable storage roots upfront before removing any database or pack.
            let db_dest = ids
                .iter()
                .any(|p| matches!(p, PackId::Database(_)))
                .then(require_db_dir);
            let tool_storage = ids
                .iter()
                .any(|p| matches!(p, PackId::Tool(_)))
                .then(require_tool_storage);
            for pid in ids {
                match pid {
                    PackId::Database(fam) => {
                        let db_dest = db_dest.as_ref().unwrap();
                        if !chipdb::present_in(db_dest, fam, false) {
                            let why = if matches!(chipdb::locate(bundled_share, fam), Some(Location::Bundled(_))) {
                                "it is bundled with this installation"
                            } else {
                                "it is not installed"
                            };
                            println!("{}: nothing to remove ({why})", fam.label());
                            continue;
                        }
                        match chipdb::remove(db_dest, fam) {
                            Ok(()) => println!("Removed the {} chip database", fam.label()),
                            Err(e) => die(EXIT_FAILED, &e),
                        }
                    }
                    PackId::Tool(pack) => {
                        let (packs_root, reg_path) = tool_storage.as_ref().unwrap();
                        match packs::remove_in(pack, packs_root) {
                            Ok(true) => println!("Removed managed pack {} ({})", pack.label(), pack.id()),
                            Ok(false) => {
                                if packs::load_registry_from(reg_path).links.contains_key(pack.id()) {
                                    println!(
                                        "{} ({}) is linked to a local folder, not a managed install; run 'fpgaflow pack unlink {}' to unlink it without deleting your folder",
                                        pack.label(),
                                        pack.id(),
                                        pack.id()
                                    );
                                } else {
                                    println!("{} ({}): nothing to remove (not installed)", pack.label(), pack.id());
                                }
                            }
                            Err(e) => die(EXIT_FAILED, &e),
                        }
                    }
                }
            }
            EXIT_OK
        }
    }
}

// ---------------------------------------------------------------------------- doctor

fn cmd_doctor(rest: &[String]) -> i32 {
    if wants_help(rest) {
        print!("{}", DOCTOR_HELP);
        return EXIT_OK;
    }
    let a = parse_args(rest, &[], &[], &[]).unwrap_or_else(|e| usage_error("doctor", &e));
    if !a.positional.is_empty() {
        usage_error("doctor", "takes no arguments");
    }
    let root = repo_root();
    println!("fpgaflow doctor: {}", root.display());
    for (name, tool) in [("Vendor Python", engine::vendor::python()), ("Quartus", engine::vendor::quartus())] {
        if let Some(path) = tool.filter(|p| p.is_file()) {
            println!("  {:<22} {:<8} {}", name, "FOUND", path.display());
        } else {
            println!("  {:<22} {:<8} for external bitstreams", name, "OPTIONAL");
        }
    }
    let mut ok = true;
    match core::read_devices_checked(&root) {
        Ok(rows) => {
            let table = core::device_table_path(&root);
            let from = if table.is_file() { table.display().to_string() } else { "built in".into() };
            println!("  {:<22} {:<8} {} devices ({from})", "device table", "OK", rows.len());
        }
        Err(e) => {
            ok = false;
            println!("  {:<22} {:<8} {}", "device table", "MISSING", e);
        }
    }
    match NativeToolchain::detect(&root) {
        Some(tc) => {
            println!("  {:<22} {:<8} {}", "toolchain", "OK", tc.root.display());
            let rep = tc.doctor();
            for it in &rep.items {
                let optional = it.name.starts_with("GHDL")
                    || it.name == engine::artix7::KIT_NAME
                    || it.name.contains("(optional)");
                let st = if it.ok {
                    "OK"
                } else if engine::is_db_item(&it.name) {
                    "NOT INSTALLED"
                } else if optional {
                    "OPTIONAL"
                } else {
                    "MISSING"
                };
                println!("  {:<22} {:<8} {}", it.name, st, it.detail);
            }
            ok &= rep.ok;
        }
        None => {
            ok = false;
            println!("  {:<22} {:<8} toolchain/bin with fpgaflow-synth not found (FPGAFLOW_TOOLCHAIN)", "toolchain", "MISSING");
        }
    }
    println!("{}", if ok { "All required tools are present." } else { "Something required is missing (see above)." });
    if ok {
        EXIT_OK
    } else {
        EXIT_FAILED
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v(s: &[&str]) -> Vec<String> {
        s.iter().map(|x| x.to_string()).collect()
    }

    const VALUED: &[&str] = &["--device", "--freq", "--out", "--constraints"];
    const SWITCHES: &[&str] = &["--no-check", "--auto-pins"];
    const ALIASES: &[(&str, &str)] = &[("-o", "--out")];

    #[test]
    fn pin_queries_infer_only_the_selected_package() {
        let part = engine::CatalogPart {
            code: "GW1NZ-1:GW1NZ-ZV1FN32I2".into(),
            package: "QFN32".into(),
            speed: "I2".into(),
            buildable: true,
            untimed: true,
        };
        for args in [v(&["--pins", "--device", &part.code]), v(&["--device", &part.code, "--pins"])] {
            let a = device_args(&args).unwrap();
            assert_eq!(a.value("--device"), Some(part.code.as_str()));
            assert_eq!(pin_package(a.value("--pins").unwrap(), Some(&part)).unwrap(), "QFN32");
        }
        assert_eq!(pin_package("qfn32", Some(&part)).unwrap(), "QFN32");
        assert!(pin_package("QFN32F", Some(&part)).is_err());
        assert!(pin_package("", None).is_err());
        assert!(device_args(&v(&["--pins", "QFN32", "--pins"])).is_err());
        assert_eq!(device_args(&v(&["--pins=QFN32"])).unwrap().value("--pins"), Some("QFN32"));
    }

    #[test]
    fn parses_values_switches_and_positionals() {
        let a = parse_args(
            &v(&["designs/x", "--device", "hx1k", "--freq=50", "-o", "out", "--no-check", "--constraints", "a.pcf", "--constraints", "b.sdc"]),
            VALUED,
            SWITCHES,
            ALIASES,
        )
        .unwrap();
        assert_eq!(a.positional, v(&["designs/x"]));
        assert_eq!(a.value("--device"), Some("hx1k"));
        assert_eq!(a.value("--freq"), Some("50"));
        assert_eq!(a.value("--out"), Some("out"));
        assert!(a.flag("--no-check"));
        assert!(!a.flag("--auto-pins"));
        assert_eq!(a.all("--constraints"), v(&["a.pcf", "b.sdc"]));
    }

    #[test]
    fn separate_routes_are_found_anywhere() {
        let route = |s: &[&str]| separate_route(&v(s));
        assert_eq!(route(&["top.v", "--device", "hx1k"]), None);
        assert_eq!(route(&["--native", "top.v"]), Some(v(&["--native", "top.v"])));
        assert_eq!(route(&["top.v", "--device", "GAL16V8", "--native"]), Some(v(&["top.v", "--device", "GAL16V8", "--native"])));
        assert_eq!(route(&["--external", "top.v"]), Some(v(&["top.v"])));
        assert_eq!(route(&["top.v", "--external", "--top", "a"]), Some(v(&["top.v", "--top", "a"])));
        assert_eq!(route(&["--", "--native"]), None);
    }

    #[test]
    fn rejects_unknown_and_incomplete_options() {
        assert!(parse_args(&v(&["--bogus"]), VALUED, SWITCHES, ALIASES).unwrap_err().contains("unknown option"));
        assert!(parse_args(&v(&["--device"]), VALUED, SWITCHES, ALIASES).unwrap_err().contains("needs a value"));
        assert!(parse_args(&v(&["--no-check=1"]), VALUED, SWITCHES, ALIASES).is_err());
        let a = parse_args(&v(&["--", "--not-an-option"]), VALUED, SWITCHES, ALIASES).unwrap();
        assert_eq!(a.positional, v(&["--not-an-option"]));
    }

    #[test]
    fn numbers_must_parse() {
        let a = parse_args(&v(&["--freq", "fast"]), VALUED, SWITCHES, ALIASES).unwrap();
        assert!(parse_num::<f64>(&a, "--freq").is_err());
        let a = parse_args(&v(&["--freq", "12.5"]), VALUED, SWITCHES, ALIASES).unwrap();
        assert_eq!(parse_num::<f64>(&a, "--freq").unwrap(), Some(12.5));
        assert_eq!(parse_num::<u32>(&a, "--seeds").unwrap(), None);
    }

    #[test]
    fn export_failure_cannot_report_success_or_mask_a_failed_check() {
        let root = engine::new_run_dir("cli_export").unwrap();
        let rep = BuildReport { out_dir: root.clone(), ..Default::default() };
        let blocked = root.join("blocked");
        fs::write(&blocked, b"keep").unwrap();
        fs::write(root.join("flow.json"), b"report").unwrap();
        assert_eq!(export_results(&rep, &blocked, EXIT_OK), core::EXIT_BUILD_FAILED);
        assert_eq!(export_results(&rep, &blocked, EXIT_FAILED), EXIT_FAILED);
        assert_eq!(fs::read(&blocked).unwrap(), b"keep");
        let out = root.join("results");
        assert_eq!(export_results(&rep, &out, EXIT_OK), EXIT_OK);
        assert_eq!(fs::read(out.join("flow.json")).unwrap(), b"report");
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn every_command_has_help() {
        for c in [
            "",
            "boards",
            "ip",
            "graph",
            "synth",
            "bitstream",
            "build",
            "sim",
            "lint",
            "scope",
            "system",
            "constraints",
            "devices",
            "doctor",
            "db",
            "pack",
            "packs",
            "version",
            "help",
        ] {
            assert!(help_text(c).is_some(), "{}", c);
        }
        assert_eq!(help_text("pack"), help_text("packs"));
        assert!(help_text("pack").unwrap().contains("link"));
        assert!(help_text("db").unwrap().contains("fpgaflow db"));
        assert!(help_text("nope").is_none());
    }

    #[test]
    fn pack_cli_argument_parsing_covers_all_subcommands() {
        use fpgaflow_studio::chipdb::Family;
        use fpgaflow_studio::packs::{PackId, ToolPack};

        assert_eq!(parse_pack_cmd(&v(&[])).unwrap(), PackCmd::List);
        assert_eq!(parse_pack_cmd(&v(&["list"])).unwrap(), PackCmd::List);
        assert_eq!(parse_pack_cmd(&v(&["status"])).unwrap(), PackCmd::Status(None));
        assert_eq!(
            parse_pack_cmd(&v(&["status", "openxc7"])).unwrap(),
            PackCmd::Status(Some(PackId::Tool(ToolPack::OpenXc7)))
        );
        assert_eq!(
            parse_pack_cmd(&v(&["status", "ice40"])).unwrap(),
            PackCmd::Status(Some(PackId::Database(Family::Ice40)))
        );
        assert_eq!(parse_pack_cmd(&v(&["dir"])).unwrap(), PackCmd::Dir);
        assert_eq!(
            parse_pack_cmd(&v(&["install", "openxc7", "--file", "xc7.tar.gz"])).unwrap(),
            PackCmd::InstallFile {
                id: Some(PackId::Tool(ToolPack::OpenXc7)),
                file: PathBuf::from("xc7.tar.gz"),
            }
        );
        assert_eq!(
            parse_pack_cmd(&v(&["install", "--file", "ice40.tar.gz"])).unwrap(),
            PackCmd::InstallFile {
                id: None,
                file: PathBuf::from("ice40.tar.gz"),
            }
        );
        assert_eq!(
            parse_pack_cmd(&v(&["install", "gowin", "ice40"])).unwrap(),
            PackCmd::InstallDownload(vec![
                PackId::Tool(ToolPack::Gowin),
                PackId::Database(Family::Ice40),
            ])
        );
        assert_eq!(
            parse_pack_cmd(&v(&["link", "cyclonev", "/opt/mistral"])).unwrap(),
            PackCmd::Link {
                pack: ToolPack::CycloneV,
                dir: PathBuf::from("/opt/mistral"),
            }
        );
        assert_eq!(
            parse_pack_cmd(&v(&["unlink", "cyclonev"])).unwrap(),
            PackCmd::Unlink(ToolPack::CycloneV)
        );
        assert_eq!(
            parse_pack_cmd(&v(&["remove", "gatemate", "nexus"])).unwrap(),
            PackCmd::Remove(vec![
                PackId::Tool(ToolPack::GateMate),
                PackId::Database(Family::Nexus),
            ])
        );

        // Error cases
        assert!(parse_pack_cmd(&v(&["link", "ice40", "/tmp"])).is_err());
        assert!(parse_pack_cmd(&v(&["link", "openxc7"])).is_err());
        assert!(parse_pack_cmd(&v(&["unlink", "ice40"])).is_err());
        assert!(parse_pack_cmd(&v(&["install"])).is_err());
        assert!(parse_pack_cmd(&v(&["status", "bogus"])).is_err());
        assert!(parse_pack_cmd(&v(&["list", "--file", "x.tar.gz"])).is_err());
        assert!(parse_pack_cmd(&v(&["bogus"])).is_err());
    }
}
