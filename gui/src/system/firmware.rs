// SPDX-License-Identifier: MPL-2.0
//! Compiles a system's C program with the user's clang or GCC and keeps it in `firmware.hex`.

use super::{config::*, files::*, generate::firmware_files};
use crate::engine::{run_proc, ProcEnd};
use crate::scope::{protocol::crc16, settings::hex};
use std::{
    collections::BTreeMap, env::{self, consts::EXE_SUFFIX}, fmt::{self, Write}, fs, io, path::{Path, PathBuf},
    process::Command, sync::atomic::{AtomicBool, AtomicU32, Ordering}, time::Duration,
};

pub const HEX_FILE: &str = "firmware.hex";
const FOLDER: &str = "firmware";
/// A program that leaves less memory than this for its stack gets a warning.
const STACK: u32 = 512;
const GCC_NAMES: &[&str] = &["riscv-none-elf-gcc", "riscv64-unknown-elf-gcc"];

// ---- the compiler

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum CompilerKind {
    Clang { lld: PathBuf },
    Gcc,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Compiler {
    pub path: PathBuf,
    pub kind: CompilerKind,
    /// The first line of `--version`.
    pub version: String,
}

/// A command for the compiler: no window, English messages and no settings meant for other programs.
fn command(path: &Path) -> Command {
    let mut c = Command::new(path);
    c.env("LC_ALL", "C");
    for name in ["CPATH", "C_INCLUDE_PATH", "LIBRARY_PATH", "COMPILER_PATH", "GCC_EXEC_PREFIX", "CCC_OVERRIDE_OPTIONS"] {
        c.env_remove(name);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        c.creation_flags(CREATE_NO_WINDOW);
    }
    c
}

/// What the program prints for one argument, if it succeeds.
fn probe(path: &Path, argument: &str) -> Option<String> {
    let mut c = command(path);
    c.arg(argument);
    let out = run_proc(c, None, Some(Duration::from_secs(20)), &mut |_| {});
    (out.code() == Some(0)).then_some(out.output)
}

type Probe<'a> = &'a dyn Fn(&Path, &str) -> Option<String>;

/// Checks that a file is a compiler for RISC-V. The error completes "PATH ...".
fn identify(
    path: &Path,
    folders: &[PathBuf],
    probe: Probe,
    reject_symlinks: bool,
) -> Result<Compiler, &'static str> {
    let exe_ok = |p: &Path| {
        if reject_symlinks {
            crate::packs::is_real_executable(p)
        } else {
            crate::packs::is_executable_following_links(p)
        }
    };
    let first_line = |text: String| text.lines().next().unwrap_or("").trim().to_string();
    if !exe_ok(path) {
        return Err("does not exist.");
    }
    let version = first_line(probe(path, "--version").ok_or("does not run.")?);
    let kind = if let Some(targets) = probe(path, "--print-targets") {
        if !targets.lines().any(|l| l.split_whitespace().next() == Some("riscv32")) {
            return Err("cannot compile for RISC-V.");
        }
        // Debian names them clang-18 and ld.lld-18.
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        let number = name.trim_end_matches(EXE_SUFFIX).strip_prefix("clang").unwrap_or("").to_string();
        let lld = path.parent().into_iter().map(Path::to_path_buf).chain(folders.iter().cloned())
            .flat_map(|dir| [format!("ld.lld{number}"), "ld.lld".into()].map(|n| dir.join(n + EXE_SUFFIX)))
            .find(|p| exe_ok(p)).ok_or("has no linker: ld.lld is missing.")?;
        CompilerKind::Clang { lld }
    } else if probe(path, "-dumpmachine").is_some_and(|m| m.trim().starts_with("riscv")) {
        CompilerKind::Gcc
    } else {
        return Err("cannot compile for RISC-V.");
    };
    Ok(Compiler { path: path.into(), kind, version })
}

#[cfg(test)]
fn find_in(chosen: Option<&Path>, folders: &[PathBuf], probe: Probe) -> Result<Compiler, String> {
    find_in_mode(chosen, folders, probe, false)
}

fn find_in_mode(
    chosen: Option<&Path>,
    folders: &[PathBuf],
    probe: Probe,
    reject_symlinks: bool,
) -> Result<Compiler, String> {
    if let Some(path) = chosen.filter(|p| !p.as_os_str().is_empty()) {
        return identify(path, folders, probe, reject_symlinks)
            .map_err(|e| format!("The chosen compiler {} {e}\n{}", path.display(), install_text(env::consts::OS)));
    }
    let exe_ok = |p: &Path| {
        if reject_symlinks {
            crate::packs::is_real_executable(p)
        } else {
            crate::packs::is_executable_following_links(p)
        }
    };
    let names = std::iter::once("clang".to_string()).chain((12..=40).rev().map(|n| format!("clang-{n}")))
        .chain(GCC_NAMES.iter().map(|n| n.to_string()));
    let mut unusable = String::new();
    for name in names {
        for path in folders.iter().map(|dir| dir.join(format!("{name}{EXE_SUFFIX}"))).filter(|p| exe_ok(p)) {
            match identify(&path, folders, probe, reject_symlinks) {
                Ok(compiler) => return Ok(compiler),
                Err(e) => { let _ = writeln!(unusable, "{} {e}", path.display()); }
            }
        }
    }
    Err(format!("No C compiler for RISC-V was found.\n{unusable}{}", install_text(env::consts::OS)))
}

/// What to install, for one of the names in `std::env::consts::OS`.
fn install_text(os: &str) -> &'static str {
    match os {
        "windows" => "Install LLVM, for example with: winget install LLVM.LLVM\n\
            Or unpack the xPack GNU RISC-V Embedded GCC and choose its riscv-none-elf-gcc.exe.",
        "macos" => "Install LLVM with Homebrew: brew install llvm lld\nApple's own clang cannot compile for RISC-V.",
        _ => "On Debian and Ubuntu: sudo apt install clang lld\nOr: sudo apt install gcc-riscv64-unknown-elf",
    }
}

/// Standard OS compiler install folders (excluding PATH).
pub(crate) fn extra_search_folders() -> Vec<PathBuf> {
    let mut list = Vec::new();
    let within = |parent: PathBuf, prefix: &str, rest: &str| {
        let mut found = fs::read_dir(parent).into_iter().flatten().flatten()
            .filter(|e| e.file_name().to_string_lossy().starts_with(prefix)).map(|e| e.path().join(rest)).collect::<Vec<_>>();
        found.sort();
        found.reverse();
        found
    };
    let var = |name: &str| env::var_os(name).map(PathBuf::from);
    const XPACK: &str = "@xpack-dev-tools/riscv-none-elf-gcc";
    if cfg!(windows) {
        for root in ["ProgramFiles", "ProgramW6432"].into_iter().filter_map(var) {
            list.push(root.join("LLVM/bin"));
        }
        if let Some(root) = var("APPDATA") {
            list.extend(within(root.join("xPacks").join(XPACK), "", ".content/bin"));
        }
    } else {
        list.extend(["/opt/homebrew/opt/llvm/bin", "/usr/local/opt/llvm/bin", "/opt/homebrew/opt/lld/bin", "/usr/local/opt/lld/bin",
            "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/opt/riscv/bin"].map(PathBuf::from));
        list.extend(within("/usr/lib".into(), "llvm-", "bin"));
        if let Some(home) = var("HOME") {
            for parent in [".local/xPacks", "Library/xPacks"] {
                list.extend(within(home.join(parent).join(XPACK), "", ".content/bin"));
            }
        }
    }
    list
}

/// The folders to search: absolute PATH entries only, then standard OS compiler folders.
fn search_folders() -> Vec<PathBuf> {
    let mut list = env::var_os("PATH")
        .map(|p| env::split_paths(&p).filter(|d| d.is_absolute()).collect::<Vec<_>>())
        .unwrap_or_default();
    list.extend(extra_search_folders());
    list
}

/// Resolves a RISC-V compiler with strict precedence:
/// explicit `chosen` > `FPGAFLOW_RISCV` env var > managed/linked `riscv` pack > bundled toolchain
/// > absolute `PATH` + OS defaults (`system_folders`).
fn find_compiler_with(
    chosen: Option<&Path>,
    env_dir: Option<PathBuf>,
    pack_dir: Option<PathBuf>,
    bundled_dir: Option<PathBuf>,
    system_folders: &[PathBuf],
    probe: Probe,
) -> Result<Compiler, String> {
    let abs_system: Vec<PathBuf> = system_folders
        .iter()
        .filter(|d| d.is_absolute())
        .cloned()
        .collect();
    let trusted_bins = |dir: &Option<PathBuf>| -> Vec<PathBuf> {
        dir.as_deref()
            .and_then(crate::packs::trusted_env_dir_path)
            .map(|d| crate::packs::riscv_bin_dirs(&d))
            .unwrap_or_default()
    };
    if let Some(path) = chosen.filter(|p| !p.as_os_str().is_empty()) {
        let mut all = Vec::new();
        for dir in [&env_dir, &pack_dir, &bundled_dir] {
            all.extend(trusted_bins(dir));
        }
        all.extend(abs_system);
        return find_in_mode(Some(path), &all, probe, false);
    }
    for dir in [&env_dir, &pack_dir, &bundled_dir] {
        let bins = trusted_bins(dir);
        if !bins.is_empty() {
            if let Ok(comp) = find_in_mode(None, &bins, probe, true) {
                return Ok(comp);
            }
        }
    }
    find_in_mode(None, &abs_system, probe, false)
}

/// The compiler at `chosen`, or the first usable one via env/pack/bundled/PATH.
/// The error says what to install.
pub fn find_compiler(chosen: Option<&Path>) -> Result<Compiler, String> {
    let bundled = crate::engine::NativeToolchain::detect(&crate::core::find_repo_root())
        .map(|tc| tc.root);
    find_compiler_with(
        chosen,
        crate::packs::env_dir(crate::packs::ToolPack::Riscv),
        crate::packs::resolve_pack_dir(crate::packs::ToolPack::Riscv),
        bundled,
        &search_folders(),
        &probe,
    )
}

// ---- its messages

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Message {
    /// Relative to the project, or empty.
    pub file: String,
    /// From 1, or 0 when the compiler names no place.
    pub line: usize,
    pub col: usize,
    pub error: bool,
    pub text: String,
}

impl fmt::Display for Message {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if !self.file.is_empty() {
            f.write_str(&self.file)?;
            for number in [self.line, self.col].into_iter().take_while(|n| *n > 0) {
                write!(f, ":{number}")?;
            }
            f.write_str(": ")?;
        }
        write!(f, "{}: {}", if self.error { "error" } else { "warning" }, self.text)
    }
}

/// `firmware/NAME` for the name of a source file in a linker message.
fn source_file(name: &str) -> String {
    let name = name.trim().rsplit(['/', '\\']).next().unwrap_or("");
    if name.ends_with(".c") || name.ends_with(".S") { format!("{FOLDER}/{name}") } else { String::new() }
}

fn undefined(symbol: &str) -> String {
    let hint = match symbol {
        "printf" | "sprintf" | "snprintf" | "puts" | "putchar" => ". Use print, print_dec and print_hex",
        "malloc" | "calloc" | "realloc" | "free" => ". The runtime has no heap",
        s if s.starts_with("__") && (s.contains("sf") || s.contains("df")) => ". The runtime has no floating point",
        _ => "",
    };
    format!("{symbol} is used but not defined{hint}")
}

/// The errors and warnings in the output of clang, GCC and their linkers.
fn messages(output: &str) -> Vec<Message> {
    let mut list: Vec<Message> = Vec::new();
    for line in output.lines().map(str::trim_end) {
        if let Some((_, name)) = line.split_once(">>> referenced by ") {
            if let Some(m) = list.last_mut().filter(|m| m.file.is_empty() && m.text.contains(" is used but not defined")) {
                m.file = source_file(name.split(':').next().unwrap_or(""));
            }
            continue;
        }
        let missing = line.split_once("undefined symbol: ").map(|(_, symbol)| (String::new(), symbol)).or_else(|| {
            let (place, symbol) = line.split_once("undefined reference to `")?;
            let name = place.split(":(").next().unwrap_or("").rsplit(": ").next().unwrap_or("");
            Some((source_file(name), symbol.trim_end_matches('\'')))
        });
        if let Some((file, symbol)) = missing {
            let text = undefined(symbol);
            if list.iter().all(|m| m.text != text) {
                list.push(Message { file, line: 0, col: 0, error: true, text });
            }
            continue;
        }
        let Some((at, mark)) = [": error: ", ": fatal error: ", ": Error: ", ": warning: ", ": Warning: "].into_iter()
            .filter_map(|mark| line.find(mark).map(|at| (at, mark))).min() else { continue };
        let text = line[at + mark.len()..].to_string();
        // The linker's own errors are in the list already.
        if ["linker command failed", "ld.lld command failed", "ld returned", "LOAD segment with RWX"].iter().any(|s| text.contains(s)) {
            continue;
        }
        let mut place = &line[..at];
        let mut numbers = Vec::new();
        while let Some((before, number)) = place.rsplit_once(':').and_then(|(b, n)| Some((b, n.parse::<usize>().ok()?))) {
            numbers.insert(0, number);
            place = before;
        }
        // Without a line number the name is that of the tool.
        let file = if numbers.is_empty() { String::new() } else { place.replace('\\', "/") };
        list.push(Message {
            file, line: numbers.first().copied().unwrap_or(0), col: numbers.get(1).copied().unwrap_or(0),
            error: !mark.to_ascii_lowercase().contains("warning"), text,
        });
    }
    list
}

// ---- compile

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Program {
    /// Whole words from address 0: code, constants and initial values.
    pub bytes: Vec<u8>,
    /// The end of the variables. The stack uses the memory above it.
    pub data_end: u32,
}

impl Program {
    /// A warning when little memory is left for the stack.
    pub fn stack_warning(&self, memory_kb: u32) -> Option<String> {
        let left = (memory_kb * 1024).saturating_sub(self.data_end);
        (left < STACK).then(|| format!("Only {left} bytes of memory are left for the stack. A program that needs more overwrites its own variables."))
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum CompileError {
    /// What to install.
    NoCompiler(String),
    Failed(Vec<Message>),
    TooLarge { bytes: u32, memory: u32 },
    Cancelled,
    Other(String),
}

impl fmt::Display for CompileError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NoCompiler(text) | Self::Other(text) => f.write_str(text),
            Self::Failed(list) => f.write_str(&list.iter().map(Message::to_string).collect::<Vec<_>>().join("\n")),
            Self::TooLarge { bytes, memory } => write!(f, "The program needs {bytes} bytes and the system has {memory} bytes of memory."),
            Self::Cancelled => f.write_str("Cancelled."),
        }
    }
}

/// The loaded bytes of a 32-bit little-endian RISC-V program that is linked to address 0.
fn read_elf(elf: &[u8], memory: u32) -> Result<Program, CompileError> {
    let broken = || CompileError::Other("The compiler wrote a file that is not a RISC-V program.".into());
    let word = |at: usize| elf.get(at..at + 4).map(|b| u32::from_le_bytes(b.try_into().expect("4 bytes"))).ok_or_else(broken);
    let half = |at: usize| elf.get(at..at + 2).map(|b| u16::from_le_bytes([b[0], b[1]]) as usize).ok_or_else(broken);
    if elf.get(..6) != Some(b"\x7fELF\x01\x01") || half(18)? != 243 {
        return Err(broken());
    }
    let (start, size, count) = (word(28)? as usize, half(42)?, half(44)?);
    let (mut bytes, mut data_end) = (Vec::new(), 0);
    for at in (0..count).map(|i| start + i * size) {
        let (kind, offset, address, length, used) = (word(at)?, word(at + 4)? as usize, word(at + 8)?, word(at + 16)?, word(at + 20)?);
        if kind != 1 || used == 0 {
            continue;
        }
        let end = address as u64 + used.max(length) as u64;
        if end > memory as u64 {
            return Err(CompileError::TooLarge { bytes: end.min(u32::MAX as u64) as u32, memory });
        }
        data_end = data_end.max(end as u32);
        let data = elf.get(offset..offset + length as usize).ok_or_else(broken)?;
        let place = address as usize..address as usize + data.len();
        if bytes.len() < place.end {
            bytes.resize(place.end.next_multiple_of(4), 0);
        }
        bytes[place].copy_from_slice(data);
    }
    Ok(Program { bytes, data_end })
}

/// Removes the linked program, also after an error.
struct Linked(PathBuf);

impl Drop for Linked {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

/// Compiles every `.c` and `.S` file in `firmware/`. Returns the program and the compiler's warnings.
/// The header and the other generated files are brought up to date first.
pub fn compile(project: &Path, s: &System, c: &Compiler, cancel: &AtomicBool) -> Result<(Hex, Vec<Message>), CompileError> {
    static COUNT: AtomicU32 = AtomicU32::new(0);
    let other = |text: String| CompileError::Other(text);
    s.validate().map_err(other)?;
    write(project, &firmware_files(s), false).map_err(|e| other(e.to_string()))?;
    // Relative names keep messages and bytes the same wherever the project lies. The linked file
    // is in the project too, because GCC for Windows may not open a temporary folder with other letters.
    let name = format!("{FOLDER}/.program-{}-{}.elf", std::process::id(), COUNT.fetch_add(1, Ordering::Relaxed));
    let linked = Linked(project.join(&name));
    let mut run = command(&c.path);
    run.current_dir(project);
    if let CompilerKind::Clang { lld } = &c.kind {
        let mut option = std::ffi::OsString::from("--ld-path=");
        option.push(lld);
        run.arg("--target=riscv32-unknown-none-elf").arg(option);
    }
    run.arg(if s.cpu.mul_div { "-march=rv32im" } else { "-march=rv32i" });
    run.args(["-mabi=ilp32", "-ffreestanding", "-nostdlib", "-static", "-Os", "-ffunction-sections", "-fdata-sections", "-Wall",
        "-Wl,--gc-sections", "-Wl,-T,firmware/link.ld", "-o", &name]);
    // Taken before the compiler reads them, so a change meanwhile still counts as newer.
    let sources = firmware_sources(project).map_err(other)?;
    run.args(sources.keys().filter(|n| n.ends_with(".c") || n.ends_with(".S")));
    let out = run_proc(run, Some(cancel), Some(Duration::from_secs(300)), &mut |_| {});
    let list = messages(&out.output);
    match out.end {
        ProcEnd::Exited(0) => {}
        ProcEnd::Exited(_) if list.iter().any(|m| m.error) => return Err(CompileError::Failed(list)),
        ProcEnd::Exited(code) => {
            let text = format!("{} ended with code {code}. {}", c.path.display(), out.output.trim());
            return Err(CompileError::Failed(vec![Message { file: String::new(), line: 0, col: 0, error: true, text }]));
        }
        ProcEnd::Cancelled => return Err(CompileError::Cancelled),
        ProcEnd::TimedOut => return Err(other(format!("{} did not finish in 5 minutes.", c.path.display()))),
        ProcEnd::SpawnFailed(e) => return Err(other(format!("Cannot run {}: {e}", c.path.display()))),
    }
    let elf = fs::read(&linked.0).map_err(|e| other(format!("Cannot read {}: {e}", linked.0.display())))?;
    let program = read_elf(&elf, s.memory_kb * 1024)?;
    Ok((Hex { interface: s.interface_hash(), sources: hash_sources(sources), memory_kb: s.memory_kb, program }, list))
}

// ---- firmware.hex

/// The sources of the program by name, `firmware/` included, without `\r`.
fn firmware_sources(project: &Path) -> Result<BTreeMap<String, Vec<u8>>, String> {
    let folder = project.join(FOLDER);
    let failed = |e: io::Error| format!("Cannot read {}: {e}", folder.display());
    let mut sources = BTreeMap::new();
    let entries = match fs::read_dir(&folder) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(sources),
        other => other.map_err(failed)?,
    };
    for entry in entries {
        let path = entry.map_err(failed)?.path();
        let name = path.file_name().unwrap_or_default().to_string_lossy().to_string();
        if path.is_file() && [".c", ".h", ".S", ".ld"].iter().any(|ext| name.ends_with(ext)) {
            let mut bytes = fs::read(&path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
            bytes.retain(|b| *b != b'\r');
            sources.insert(format!("{FOLDER}/{name}"), bytes);
        }
    }
    Ok(sources)
}

/// The first 8 bytes of SHA-256 over the program's sources.
pub fn firmware_hash(project: &Path) -> Result<[u8; 8], String> {
    Ok(hash_sources(firmware_sources(project)?))
}

/// The compiled program, as the block RAM and the loader get it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Hex {
    /// `System::interface_hash` of the system it was compiled for.
    pub interface: [u8; 8],
    /// `firmware_hash` of its sources, or 0 for `idle`.
    pub sources: [u8; 8],
    pub memory_kb: u32,
    pub program: Program,
}

impl Hex {
    pub fn write(&self, project: &Path) -> Result<(), String> {
        let Program { bytes, data_end } = &self.program;
        let mut text = format!(
            "// The program for the block RAM, compiled by LogicRook Studio from {FOLDER}/.\n\
             // interface {} sources {}\n// bytes {} data_end {data_end} memory_kb {} crc {:04x}\n",
            hex(&self.interface), hex(&self.sources), bytes.len(), self.memory_kb, crc16(bytes));
        // A word without a value would be unknown in simulation.
        for at in (0..self.memory_kb as usize * 1024).step_by(4) {
            let word = bytes.get(at..at + 4).map_or(0, |b| u32::from_le_bytes(b.try_into().expect("4 bytes")));
            let _ = writeln!(text, "{word:08x}");
        }
        replace(&project.join(HEX_FILE), &text)
    }

    pub fn read(project: &Path) -> Result<Option<Self>, String> {
        let path = project.join(HEX_FILE);
        let text = match fs::read_to_string(&path) {
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
            other => other.map_err(|e| format!("Cannot read {}: {e}", path.display()))?,
        };
        Self::parse(&text).map(Some).ok_or_else(|| format!("{} is damaged or not from Studio. Compile the program again.", path.display()))
    }

    fn parse(text: &str) -> Option<Self> {
        let mut fields = BTreeMap::new();
        let mut words = Vec::new();
        for line in text.lines() {
            if let Some(note) = line.strip_prefix("//") {
                let note = note.split_whitespace().collect::<Vec<_>>();
                fields.extend(note.chunks_exact(2).map(|pair| (pair[0], pair[1])));
            } else {
                words.extend((line.len() == 8).then(|| u32::from_str_radix(line, 16).ok()).flatten()?.to_le_bytes());
            }
        }
        let number = |name: &str| fields.get(name)?.parse::<u32>().ok();
        let hash = |name: &str| Some(u64::from_str_radix(fields.get(name)?, 16).ok()?.to_be_bytes());
        let (size, memory_kb) = (number("bytes")? as usize, number("memory_kb")?);
        if words.len() as u64 != memory_kb as u64 * 1024 || size > words.len() || size % 4 != 0 {
            return None;
        }
        let padding = words.split_off(size);
        if padding.iter().any(|b| *b != 0) || u16::from_str_radix(fields.get("crc")?, 16).ok()? != crc16(&words) {
            return None;
        }
        Some(Self {
            interface: hash("interface")?, sources: hash("sources")?, memory_kb,
            program: Program { bytes: words, data_end: number("data_end")? },
        })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ProgramState {
    Current,
    /// The sources changed since. The program still fits the system.
    SourceNewer,
    /// Compiled for other addresses, memory or CPU options.
    OtherSystem,
    Missing,
}

/// How `firmware.hex` relates to the system and the sources.
pub fn program_state(project: &Path, s: &System) -> Result<ProgramState, String> {
    Ok(match Hex::read(project)? {
        None => ProgramState::Missing,
        Some(hex) if hex.interface != s.interface_hash() || hex.memory_kb != s.memory_kb => ProgramState::OtherSystem,
        Some(hex) if hex.sources != firmware_hash(project)? => ProgramState::SourceNewer,
        Some(_) => ProgramState::Current,
    })
}

/// A program that waits for ever, for any system.
pub fn idle(s: &System) -> Hex {
    // jal zero, 0
    let program = Program { bytes: 0x6fu32.to_le_bytes().into(), data_end: 4 };
    Hex { interface: s.interface_hash(), sources: [0; 8], memory_kb: s.memory_kb, program }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::system::{regenerate_with, Blocks};
    use crate::workspace::BOARD_PRESETS;

    struct Folder(PathBuf);

    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    impl Folder {
        fn new() -> Self {
            Self(crate::engine::test_dir().unwrap())
        }

        /// An empty executable file in a new folder below this one.
        fn fake(&self, folder: &str, name: &str) -> PathBuf {
            let path = self.0.join(folder).join(format!("{name}{EXE_SUFFIX}"));
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(&path, "").unwrap();
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
            }
            path
        }
    }

    /// A project with generated files and this main program.
    fn project(folder: &Path, main: &str) -> System {
        fs::create_dir_all(folder).unwrap();
        fs::write(folder.join("design.cfg"), "TOP=demo\n").unwrap();
        let s = System::new(BOARD_PRESETS.iter().find(|b| b.id == "ice40hx8k").unwrap()).unwrap();
        s.save(folder).unwrap();
        regenerate_with(folder, &s, &Blocks::new(), false).unwrap();
        fs::write(folder.join("firmware/main.c"), main).unwrap();
        s
    }

    fn fake_probe(path: &Path, argument: &str) -> Option<String> {
        let path = path.to_string_lossy().to_string();
        let gcc = path.contains("gcc");
        match argument {
            _ if path.contains("broken") => None,
            "--version" if gcc => Some("riscv-none-elf-gcc (xPack) 15.2.0\nmore".into()),
            "--version" => Some("clang version 23.1.7 (url)\nTarget: x".into()),
            "-dumpmachine" => Some(if path.contains("riscv") { "riscv-none-elf" } else { "x86_64-w64-mingw32" }.into()),
            "--print-targets" if gcc => None,
            "--print-targets" if path.contains("apple") => Some("  Registered Targets:\n    arm64 - ARM64\n".into()),
            "--print-targets" => Some("  Registered Targets:\n    riscv32    - 32-bit RISC-V\n    riscv64 - 64-bit\n".into()),
            _ => None,
        }
    }

    #[test]
    fn finds_compilers() {
        let f = Folder::new();
        let dirs = |names: &[&str]| names.iter().map(|n| f.0.join(n)).collect::<Vec<_>>();
        let find = |chosen: Option<&Path>, names: &[&str]| find_in(chosen, &dirs(names), &fake_probe);
        assert!(find(None, &["nowhere"]).unwrap_err().contains("No C compiler for RISC-V"));

        let gcc = f.fake("gcc tools", "riscv-none-elf-gcc");
        let debian = f.fake("debian", "riscv64-unknown-elf-gcc");
        let got = find(None, &["nowhere", "gcc tools"]).unwrap();
        assert_eq!((got.path, got.kind, got.version.as_str()), (gcc.clone(), CompilerKind::Gcc, "riscv-none-elf-gcc (xPack) 15.2.0"));
        assert_eq!(find(None, &["debian"]).unwrap().path, debian);

        // clang needs lld and the RISC-V target. Without either, another compiler is used.
        let bare = f.fake("bare", "clang");
        let text = find(None, &["bare"]).unwrap_err();
        assert!(text.contains("ld.lld") && text.contains(&bare.display().to_string()), "{text}");
        assert_eq!(find(None, &["bare", "gcc tools"]).unwrap().path, gcc);
        f.fake("apple", "clang");
        f.fake("apple", "ld.lld");
        assert_eq!(find(None, &["apple", "gcc tools"]).unwrap().path, gcc);
        assert!(find(None, &["apple"]).unwrap_err().contains("RISC-V"));

        let (clang, lld) = (f.fake("llvm", "clang"), f.fake("llvm", "ld.lld"));
        let got = find(None, &["gcc tools", "llvm"]).unwrap();
        assert_eq!((got.path, got.kind), (clang, CompilerKind::Clang { lld }));
        // Homebrew has lld in another folder, and Debian adds the version to both names.
        let (other, lld) = (f.fake("brew", "clang"), f.fake("brew lld", "ld.lld"));
        assert_eq!(find(None, &["brew", "brew lld"]).unwrap().kind, CompilerKind::Clang { lld });
        let (numbered, lld) = (f.fake("numbered", "clang-18"), f.fake("numbered", "ld.lld-18"));
        let got = find(None, &["numbered"]).unwrap();
        assert_eq!((got.path, got.kind), (numbered, CompilerKind::Clang { lld }));

        // A chosen path is used before all others, and nothing else replaces it.
        assert_eq!(find(Some(&gcc), &["llvm"]).unwrap().path, gcc);
        assert_eq!(find(Some(&other), &["brew lld"]).unwrap().path, other);
        for wrong in [f.0.join("nothing.exe"), f.fake("broken", "clang"), f.fake("host", "gcc")] {
            let text = find(Some(&wrong), &["llvm", "gcc tools"]).unwrap_err();
            assert!(text.contains(&wrong.display().to_string()), "{text}");
        }
        assert!(find(Some(Path::new("")), &["llvm"]).is_ok());
    }

    #[test]
    fn compiler_precedence_chosen_over_env_over_pack_over_bundled_over_path() {
        let f = Folder::new();
        // PATH has clang + ld.lld; bundled has gcc; pack has gcc; env has gcc; chosen has gcc.
        let path_clang = f.fake("path_bin", "clang");
        f.fake("path_bin", "ld.lld");
        let bundled_gcc = f.fake("bundled/bin", "riscv-none-elf-gcc");
        let pack_gcc = f.fake("pack/bin", "riscv-none-elf-gcc");
        let env_gcc = f.fake("env/bin", "riscv-none-elf-gcc");
        let chosen_gcc = f.fake("chosen", "riscv64-unknown-elf-gcc");
        let sys = vec![PathBuf::from("relative_untrusted_dir"), f.0.join("path_bin")];

        // Relative PATH entries are ignored; absolute PATH finds clang.
        assert!(find_compiler_with(None, None, None, None, &[PathBuf::from(".")], &fake_probe).is_err());
        let got = find_compiler_with(None, None, None, None, &sys, &fake_probe).unwrap();
        assert_eq!(got.path, path_clang);

        // Bundled toolchain beats PATH.
        let got = find_compiler_with(None, None, None, Some(f.0.join("bundled")), &sys, &fake_probe).unwrap();
        assert_eq!(got.path, bundled_gcc);

        // Managed/linked pack beats bundled and PATH (even when pack is GCC and PATH is clang!).
        let got = find_compiler_with(None, None, Some(f.0.join("pack")), Some(f.0.join("bundled")), &sys, &fake_probe).unwrap();
        assert_eq!(got.path, pack_gcc);

        // FPGAFLOW_RISCV env var beats pack, bundled and PATH.
        let got = find_compiler_with(
            None,
            Some(f.0.join("env")),
            Some(f.0.join("pack")),
            Some(f.0.join("bundled")),
            &sys,
            &fake_probe,
        )
        .unwrap();
        assert_eq!(got.path, env_gcc);

        // Explicit chosen compiler beats everything.
        let got = find_compiler_with(
            Some(&chosen_gcc),
            Some(f.0.join("env")),
            Some(f.0.join("pack")),
            Some(f.0.join("bundled")),
            &sys,
            &fake_probe,
        )
        .unwrap();
        assert_eq!(got.path, chosen_gcc);
    }

    #[test]
    fn symlinked_higher_priority_compiler_or_linker_falls_back_to_real_candidate() {
        let f = Folder::new();
        let target_clang = f.fake("target_llvm/bin", "clang");
        let target_lld = f.fake("target_llvm/bin", "ld.lld");
        let pack_gcc = f.fake("valid_pack/bin", "riscv-none-elf-gcc");
        let bundled_clang = f.fake("valid_bundled/bin", "clang");
        let bundled_lld = f.fake("valid_bundled/bin", "ld.lld");

        // Higher-priority env_dir has a symlinked bin/ (or symlinked clang + ld.lld on Unix);
        // lower-priority valid_pack has a real non-symlink compiler -> valid_pack MUST win!
        let sym_env = f.0.join("sym_env");
        fs::create_dir_all(&sym_env).unwrap();
        #[cfg(windows)]
        {
            assert!(Command::new("cmd")
                .args(["/c", "mklink", "/J"])
                .arg(sym_env.join("bin"))
                .arg(f.0.join("target_llvm").join("bin"))
                .stdout(std::process::Stdio::null())
                .stderr(std::process::Stdio::null())
                .status()
                .unwrap()
                .success());
            let _ = (&target_clang, &target_lld);
        }
        #[cfg(unix)]
        {
            fs::create_dir_all(sym_env.join("bin")).unwrap();
            std::os::unix::fs::symlink(&target_clang, sym_env.join("bin").join(format!("clang{EXE_SUFFIX}"))).unwrap();
            std::os::unix::fs::symlink(&target_lld, sym_env.join("bin").join(format!("ld.lld{EXE_SUFFIX}"))).unwrap();
        }
        let got = find_compiler_with(
            None,
            Some(sym_env.clone()),
            Some(f.0.join("valid_pack")),
            Some(f.0.join("valid_bundled")),
            &[],
            &fake_probe,
        )
        .unwrap();
        assert_eq!(got.path, pack_gcc, "symlinked higher-priority env must not beat real pack");

        // On Unix, real clang + symlinked ld.lld in higher-priority pack must fall back to real bundled clang+ld.lld.
        #[cfg(unix)]
        {
            let sym_lld_pack = f.0.join("sym_lld_pack");
            f.fake("sym_lld_pack/bin", "clang");
            std::os::unix::fs::symlink(&target_lld, sym_lld_pack.join("bin").join(format!("ld.lld{EXE_SUFFIX}"))).unwrap();
            let got = find_compiler_with(
                None,
                None,
                Some(sym_lld_pack),
                Some(f.0.join("valid_bundled")),
                &[],
                &fake_probe,
            )
            .unwrap();
            assert_eq!(got.path, bundled_clang);
            assert_eq!(got.kind, CompilerKind::Clang { lld: bundled_lld.clone() });
        }
        let _ = (&bundled_clang, &bundled_lld);
        let _ = crate::chipdb::delete(&sym_env.join("bin"));
    }

    #[test]
    fn install_text_fits_the_system() {
        let [windows, linux, macos] = ["windows", "linux", "macos"].map(install_text);
        assert!(windows.contains("winget install LLVM.LLVM"), "{windows}");
        assert!(linux.contains("apt install clang lld"), "{linux}");
        assert!(macos.contains("brew install llvm lld"), "{macos}");
    }

    fn message(file: &str, line: usize, col: usize, error: bool, text: &str) -> Message {
        Message { file: file.into(), line, col, error, text: text.into() }
    }

    #[test]
    fn messages_are_parsed() {
        let clang = "firmware/a.c:1:10: fatal error: 'nofile.h' file not found\r\n    1 | #include \"nofile.h\"\r\n\
            firmware\\b.c:3:12: error: use of undeclared identifier 'missing'\n2 errors generated.\n\
            D:\\My Designs\\x\\firmware\\main.c:2:9: warning: unused variable 'unused' [-Wunused-variable]\n\
            firmware/d.S:1:5: error: unrecognized instruction mnemonic\n";
        assert_eq!(messages(clang), [
            message("firmware/a.c", 1, 10, true, "'nofile.h' file not found"),
            message("firmware/b.c", 3, 12, true, "use of undeclared identifier 'missing'"),
            message("D:/My Designs/x/firmware/main.c", 2, 9, false, "unused variable 'unused' [-Wunused-variable]"),
            message("firmware/d.S", 1, 5, true, "unrecognized instruction mnemonic"),
        ]);
        let gcc = "firmware/b.c: In function 'main':\nfirmware/b.c:3:12: error: 'missing' undeclared (first use in this function)\n\
            firmware/b.c:3:12: note: each undeclared identifier is reported only once\n\
            firmware/d.S: Assembler messages:\nfirmware/d.S:1: Error: unrecognized opcode `bogus a0,a1'\n";
        assert_eq!(messages(gcc), [
            message("firmware/b.c", 3, 12, true, "'missing' undeclared (first use in this function)"),
            message("firmware/d.S", 1, 0, true, "unrecognized opcode `bogus a0,a1'"),
        ]);
        let lld = "ld.lld: error: undefined symbol: undefined_one\n>>> referenced by c.c\n\
            >>>               D:\\Temp\\c-6c2186.o:(main)\n\nld.lld: error: undefined symbol: __addsf3\n>>> referenced by c.c\n\
            >>>               D:\\Temp\\c-6c2186.o:(main)\n>>> referenced by c.c\nclang: error: linker command failed with exit code 1\n";
        let gnu = "D:/My Tools/bin/ld.exe: D:\\Temp\\ccCskwYE.o: in function `main':\n\
            c.c:(.text.startup+0x8): undefined reference to `undefined_one'\n\
            D:/My Tools/bin/ld.exe: c.c:(.text.startup+0x14): undefined reference to `__addsf3'\n\
            D:/My Tools/bin/ld.exe: c.c:(.text.startup+0x18): undefined reference to `__addsf3'\n\
            D:/My Tools/bin/ld.exe: warning: firmware/x.elf has a LOAD segment with RWX permissions\n\
            collect2.exe: error: ld returned 1 exit status\n";
        // Clang 18 names the linker itself in its last line.
        let lld_18 = lld.replace("linker command failed with exit code 1", "ld.lld command failed with exit code 1 (use -v to see invocation)");
        assert_ne!(lld_18, lld);
        for text in [lld, &lld_18, gnu] {
            let got = messages(text);
            assert_eq!(got.len(), 2, "{got:?}");
            assert_eq!(got[0], message("firmware/c.c", 0, 0, true, "undefined_one is used but not defined"));
            assert!(got[1].text.starts_with("__addsf3 is used but not defined") && got[1].text.contains("floating point"));
        }
        assert_eq!(messages("clang: error: unknown argument '-x'\n"), [message("", 0, 0, true, "unknown argument '-x'")]);
    }

    #[test]
    fn hex_round_trip() {
        let f = Folder::new();
        let s = project(&f.0, "int main(void) { return 0; }\n");
        assert_eq!(program_state(&f.0, &s).unwrap(), ProgramState::Missing);
        assert!(Hex::read(&f.0).unwrap().is_none());
        let program = Program { bytes: vec![0x6f, 0, 0, 0, 1, 2, 3, 4], data_end: 20 };
        let hex = Hex { interface: s.interface_hash(), sources: firmware_hash(&f.0).unwrap(), memory_kb: s.memory_kb, program };
        hex.write(&f.0).unwrap();
        assert_eq!(Hex::read(&f.0).unwrap().unwrap(), hex);
        assert_eq!(program_state(&f.0, &s).unwrap(), ProgramState::Current);
        // $readmemh must give every word of the memory a value.
        let text = fs::read_to_string(f.0.join("firmware.hex")).unwrap();
        let words = text.lines().filter(|l| !l.starts_with("//")).collect::<Vec<_>>();
        assert_eq!((words.len(), words[0], words[1], words[2047]), (2048, "0000006f", "04030201", "00000000"));
        // Line ends do not matter, in the program or its sources.
        fs::write(f.0.join("firmware.hex"), text.replace('\n', "\r\n")).unwrap();
        fs::write(f.0.join("firmware/main.c"), "int main(void) { return 0; }\r\n").unwrap();
        assert_eq!(program_state(&f.0, &s).unwrap(), ProgramState::Current);

        fs::write(f.0.join("firmware/extra.h"), "").unwrap();
        assert_eq!(program_state(&f.0, &s).unwrap(), ProgramState::SourceNewer);
        let mut other = s.clone();
        other.cpu.mul_div = true;
        assert_eq!(program_state(&f.0, &other).unwrap(), ProgramState::OtherSystem);

        for bad in ["", "00000013\n", &text[..text.len() / 2], &text.replace("04030201", "0403020x"), &text.replace("04030201", "04030202")] {
            fs::write(f.0.join("firmware.hex"), bad).unwrap();
            let e = Hex::read(&f.0).unwrap_err();
            assert!(e.contains("firmware.hex") && e.contains("ompile"), "{e}");
        }
    }

    #[test]
    fn idle_waits_on_every_system() {
        let f = Folder::new();
        for board in ["ice40hx8k", "ulx3s"] {
            let s = System::new(BOARD_PRESETS.iter().find(|b| b.id == board).unwrap()).unwrap();
            let hex = idle(&s);
            assert_eq!(hex.interface, s.interface_hash());
            // jal zero, 0
            assert_eq!(hex.program, Program { bytes: vec![0x6f, 0, 0, 0], data_end: 4 });
            hex.write(&f.0).unwrap();
            assert_eq!(Hex::read(&f.0).unwrap().unwrap(), hex);
        }
    }

    #[test]
    fn stack_warning_below_512_bytes() {
        let program = |data_end| Program { bytes: vec![0; 4], data_end };
        assert_eq!(program(8192 - 512).stack_warning(8), None);
        let text = program(8192 - 508).stack_warning(8).unwrap();
        assert!(text.contains("508 bytes"), "{text}");
        assert!(program(8192).stack_warning(8).unwrap().contains("0 bytes"));
    }

    /// One loaded segment with `data` and `memory` bytes at `address`.
    fn elf(address: u32, data: &[u8], memory: u32) -> Vec<u8> {
        let mut e = vec![0; 84];
        e[..7].copy_from_slice(b"\x7fELF\x01\x01\x01");
        e[18] = 243;
        for (at, value) in [(28, 52), (52, 1), (56, 84), (60, address), (64, address), (68, data.len() as u32), (72, memory)] {
            e[at..at + 4].copy_from_slice(&u32::to_le_bytes(value));
        }
        (e[42], e[44]) = (32, 1);
        e.extend(data);
        e
    }

    #[test]
    fn programs_are_read_from_elf() {
        assert_eq!(read_elf(&elf(4, &[1, 2, 3], 9), 4096).unwrap(), Program { bytes: vec![0, 0, 0, 0, 1, 2, 3, 0], data_end: 13 });
        for (address, memory) in [(0, 4097), (0x1000_0000, 4), (0xffff_fffc, 16)] {
            let Err(CompileError::TooLarge { bytes, memory: 4096 }) = read_elf(&elf(address, &[1], memory), 4096) else { panic!() };
            assert!(bytes > 4096);
        }
        let good = elf(0, &[1, 2, 3, 4], 4);
        for bad in [&good[..60], &good[..86], &b"MZ"[..], &[]] {
            assert!(matches!(read_elf(bad, 4096), Err(CompileError::Other(_))));
        }
        let text = CompileError::TooLarge { bytes: 9000, memory: 8192 }.to_string();
        assert!(text.contains("9000") && text.contains("8192"), "{text}");
    }

    /// The compilers named in FPGAFLOW_RISCV_CC, separated like PATH, or the one that Studio finds.
    fn compilers() -> Vec<Compiler> {
        match std::env::var_os("FPGAFLOW_RISCV_CC") {
            Some(list) => std::env::split_paths(&list).map(|p| find_compiler(Some(&p)).unwrap()).collect(),
            None => vec![find_compiler(None).unwrap()],
        }
    }

    const SECTIONS: &str = "#include \"system.h\"\nstatic volatile int data = 0x1234;\nstatic volatile int zero[3];\n\
        static const volatile unsigned char table[5] = {1, 2, 3, 4, 250};\n\
        int main(void) { zero[1] += 2; return data + zero[0] + zero[1] + table[4]; }\n";

    #[test]
    #[ignore = "needs a RISC-V compiler"]
    fn compiles_in_awkward_folder() {
        let f = Folder::new();
        for c in compilers() {
            let built = ["plain", "my projekt ž"].map(|name| {
                let dir = f.0.join(name);
                let _ = fs::remove_dir_all(&dir);
                let s = project(&dir, SECTIONS);
                let before = fs::read_dir(dir.join("firmware")).unwrap().count();
                let (hex, warnings) = compile(&dir, &s, &c, &AtomicBool::new(false)).unwrap();
                hex.write(&dir).unwrap();
                assert_eq!(program_state(&dir, &s).unwrap(), ProgramState::Current);
                assert!(warnings.is_empty(), "{warnings:?}");
                assert_eq!(fs::read_dir(dir.join("firmware")).unwrap().count(), before);
                hex.program
            });
            assert_eq!(built[0], built[1], "{}", c.version);
            let Program { bytes, data_end } = &built[0];
            assert!(bytes.windows(4).any(|w| w == [0x34, 0x12, 0, 0]) && bytes.windows(5).any(|w| w == [1, 2, 3, 4, 250]));
            assert!(*data_end as usize >= bytes.len() + 12, "{data_end}");
        }
    }

    /// GCC once replaced the loop in __muldi3 with a call to __muldi3.
    #[test]
    #[ignore = "needs a RISC-V compiler"]
    fn runtime_functions_do_not_call_themselves() {
        let f = Folder::new();
        project(&f.0, "");
        for c in compilers() {
            for (level, arch) in [("-Os", "rv32i"), ("-O2", "rv32i"), ("-O3", "rv32i"), ("-Os", "rv32im")] {
                let mut run = command(&c.path);
                if c.kind != CompilerKind::Gcc {
                    run.arg("--target=riscv32-unknown-none-elf");
                }
                run.current_dir(&f.0).args([level, "-mabi=ilp32", "-ffreestanding", "-S", "-o", "runtime.s", "firmware/runtime.c"]);
                run.arg(format!("-march={arch}"));
                let out = run_proc(run, None, None, &mut |_| {});
                assert_eq!(out.code(), Some(0), "{}", out.output);
                let mut calls: BTreeMap<String, Vec<String>> = BTreeMap::new();
                let (mut function, mut functions) = (String::new(), 0);
                for line in fs::read_to_string(f.0.join("runtime.s")).unwrap().lines() {
                    let words = line.split_whitespace().collect::<Vec<_>>();
                    match words[..] {
                        [name, ..] if name.ends_with(':') && !name.starts_with('.') && !line.starts_with(char::is_whitespace) => {
                            function = name.trim_end_matches(':').into();
                            functions += 1;
                        }
                        ["call" | "tail" | "j" | "jal", name, ..] if !name.starts_with('.') => calls.entry(function.clone()).or_default().push(name.into()),
                        _ => {}
                    }
                }
                assert!(functions > 20, "{functions}");
                for start in calls.keys() {
                    let mut reached = calls[start].clone();
                    let mut at = 0;
                    while at < reached.len() {
                        assert_ne!(&reached[at], start, "{} {level} {arch}: {start} calls itself", c.version);
                        for name in calls.get(&reached[at]).into_iter().flatten() {
                            if !reached.contains(name) {
                                reached.push(name.clone());
                            }
                        }
                        at += 1;
                    }
                }
            }
        }
    }

    #[test]
    #[ignore = "needs a RISC-V compiler"]
    fn compile_errors_are_reported() {
        let f = Folder::new();
        let dir = f.0.join("my projekt ž");
        for c in compilers() {
            let _ = fs::remove_dir_all(&dir);
            let s = project(&dir, "");
            let attempt = |main: &str| {
                fs::write(dir.join("firmware/main.c"), main).unwrap();
                compile(&dir, &s, &c, &AtomicBool::new(false))
            };
            let Err(CompileError::Failed(list)) = attempt("int main(void) {\n    return missing;\n}\n") else { panic!() };
            assert_eq!((list[0].file.as_str(), list[0].line, list[0].error), ("firmware/main.c", 2, true));
            let Err(CompileError::Failed(list)) = attempt("extern int far;\nint main(void) { return far; }\n") else { panic!() };
            assert_eq!(list, [message("firmware/main.c", 0, 0, true, "far is used but not defined")]);
            let (_, warnings) = attempt("int main(void) {\n    int unused;\n    return 0;\n}\n").unwrap();
            assert_eq!((warnings.len(), warnings[0].line, warnings[0].error), (1, 2, false));
            let large = "static char big[9000];\nint main(void) { return big[((volatile int *)big)[0]]; }\n";
            assert!(matches!(attempt(large), Err(CompileError::TooLarge { bytes: 9000.., memory: 8192 })));
            assert!(matches!(compile(&dir, &s, &c, &AtomicBool::new(true)), Err(CompileError::Cancelled)));
            // A stale header would give wrong addresses, so it is refreshed. A changed one is not replaced.
            let mut fan = s.clone();
            fan.add("fan", crate::system::Kind::Pwm { channels: 1, bits: 8 }).unwrap();
            fs::write(dir.join("firmware/main.c"), "#include \"system.h\"\nint main(void) { return FAN_SLOT; }\n").unwrap();
            compile(&dir, &fan, &c, &AtomicBool::new(false)).unwrap();
            let header = dir.join("firmware/system.h");
            fs::write(&header, fs::read_to_string(&header).unwrap() + "// mine\n").unwrap();
            let Err(CompileError::Other(text)) = compile(&dir, &fan, &c, &AtomicBool::new(false)) else { panic!() };
            assert!(text.contains("firmware/system.h"), "{text}");
        }
    }
}
