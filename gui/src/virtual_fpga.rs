// SPDX-License-Identifier: MPL-2.0
//! A small interactive Icarus bench, independent of the programming target.
//! Only one batch may be in flight, so pausing cannot leave a backlog of steps.
use super::*;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::Stdio;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const DEMO: &str = r#"module virtual_top(
    input wire clk, rst,
    input wire [7:0] sw,
    input wire [1:0] btn,
    output wire [7:0] led
);
    reg [7:0] count;
    always @(posedge clk) begin
        if (rst || btn[0]) count <= 0;
        else if (!btn[1]) count <= count + 1'b1;
    end
    assign led = count ^ sw;
endmodule
"#;

#[path = "virtual_fpga/adapter.rs"]
mod adapter;
#[path = "virtual_fpga/panel.rs"]
mod panel;
#[path = "virtual_fpga/scope.rs"]
mod scope;
use adapter::Adapter;
use panel::{low_mask, Panel};

const FRAME: usize = 16 + 8 * 7;
struct Scratch(PathBuf);
impl Drop for Scratch {
    fn drop(&mut self) {
        // `Session::compile` created it under a new name.
        let _ = fs::remove_dir_all(&self.0);
    }
}

struct Session {
    child: Child,
    replies: Receiver<[u8; FRAME]>,
    serial: Receiver<u8>,
    bus: Receiver<String>,
    video: Receiver<Vec<u8>>,
    _dir: Scratch,
}
impl Drop for Session {
    fn drop(&mut self) {
        // The window waits here, and stopping a whole process tree takes Windows 0.4 s. The simulator starts no
        // programs. One behind a launcher ends by itself when its input closes.
        self.child.stdin.take();
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
struct StagedSession {
    vhdl_files: Vec<PathBuf>,
    verilog_files: Vec<PathBuf>,
    include_dirs: Vec<PathBuf>,
    system_files: Vec<String>,
}

const DATA_EXTS: &[&str] = &["hex", "mem", "bin", "mif", "dat", "init", "coe"];

fn is_data_ext(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| DATA_EXTS.iter().any(|k| e.eq_ignore_ascii_case(k)))
}

fn validate_overlay_rel(rel: &Path) -> Result<PathBuf, String> {
    use std::path::Component;
    if rel.as_os_str().is_empty()
        || rel
            .components()
            .any(|c| !matches!(c, Component::Normal(_) | Component::CurDir))
    {
        return Err(format!("Unsafe project overlay path: {}", rel.display()));
    }
    let clean: PathBuf = rel
        .components()
        .filter_map(|c| match c {
            Component::Normal(p) => Some(p),
            _ => None,
        })
        .collect();
    if clean.as_os_str().is_empty() {
        return Err(format!("Unsafe project overlay path: {}", rel.display()));
    }
    Ok(clean)
}

/// Copies memory initialisation files (`.hex`, `.mem`, ...) from `project_dir` into `dest`,
/// returning an error if any directory or file copy fails.
fn copy_project_data_files(project_dir: &Path, dest: &Path) -> Result<usize, String> {
    fn walk(
        dir: &Path,
        rel: &Path,
        depth: usize,
        out: &mut Vec<(PathBuf, PathBuf)>,
    ) -> Result<(), String> {
        let rd = fs::read_dir(dir)
            .map_err(|e| format!("Cannot read project directory {}: {e}", dir.display()))?;
        for entry in rd {
            let e = entry.map_err(|e| format!("Cannot read entry in {}: {e}", dir.display()))?;
            let p = e.path();
            let name = e.file_name().to_string_lossy().to_string();
            if p.is_dir() {
                let l = name.to_lowercase();
                if depth < 3
                    && !name.starts_with('.')
                    && !matches!(l.as_str(), "build" | "target" | "node_modules")
                {
                    walk(&p, &rel.join(&name), depth + 1, out)?;
                }
            } else if is_data_ext(&p) {
                let meta = fs::metadata(&p)
                    .map_err(|e| format!("Cannot read metadata for {}: {e}", p.display()))?;
                if meta.len() <= 64 * 1024 * 1024 {
                    out.push((p, rel.join(&name)));
                }
            }
        }
        Ok(())
    }
    let mut found = Vec::new();
    walk(project_dir, Path::new(""), 0, &mut found)?;
    for (src, rel) in &found {
        let dst = dest.join(rel);
        if let Some(parent) = dst.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("Cannot create staging directory for {}: {e}", rel.display()))?;
        }
        fs::copy(src, &dst)
            .map_err(|e| format!("Cannot copy data file {}: {e}", rel.display()))?;
    }
    Ok(found.len())
}

fn push_unique_dir(dirs: &mut Vec<PathBuf>, dir: PathBuf) {
    if !dirs.iter().any(|d| d == &dir) {
        dirs.push(dir);
    }
}

/// Stages project data files, dirty editor overlays (top, child modules, includes, memory files),
/// and resolved HDL sources into `dir` BEFORE running GHDL or Icarus Verilog.
/// When `adapter.isolated_snapshot` is true, ALL data files, headers, and dependencies are staged
/// strictly from preload-time snapshots and `-I` include directories point ONLY inside `dir`.
fn stage_session_files(
    dir: &Path,
    source: &str,
    bench: &str,
    adapter: &Adapter,
) -> Result<StagedSession, String> {
    let mut include_dirs: Vec<PathBuf> = Vec::new();
    let mut system_files: Vec<String> = Vec::new();

    // 1. Stage memory/data files FIRST so GHDL elaboration AND Icarus/vvp see them.
    if adapter.isolated_snapshot {
        for (raw_rel, bytes) in &adapter.data_snapshots {
            let rel = validate_overlay_rel(raw_rel)?;
            let dst = dir.join(&rel);
            if let Some(parent) = dst.parent() {
                fs::create_dir_all(parent).map_err(|e| {
                    format!("Cannot stage data snapshot {}: {e}", rel.display())
                })?;
            }
            fs::write(&dst, bytes)
                .map_err(|e| format!("Cannot stage data snapshot {}: {e}", rel.display()))?;
        }
    } else if let Some(project) = adapter.system.as_ref().and_then(|s| s.project.as_ref()) {
        copy_project_data_files(project, dir)?;
        let sources = dir.join("src");
        fs::create_dir_all(&sources).map_err(|e| e.to_string())?;
        system_files = fpgaflow_studio::system::copy_sources(project, &sources)?;
    } else if let Some(project) = adapter.project_dir.as_ref() {
        copy_project_data_files(project, dir)?;
    }

    // 2. Stage ALL dirty overlays (data files into `dir/<rel>`, HDL/headers into `dir/overlay/<rel>`).
    let overlay_root = dir.join("overlay");
    let mut staged_overlays: std::collections::BTreeMap<PathBuf, PathBuf> =
        std::collections::BTreeMap::new();
    if !adapter.overlays.is_empty() {
        push_unique_dir(&mut include_dirs, overlay_root.clone());
    }
    for (raw_rel, text) in &adapter.overlays {
        let rel = validate_overlay_rel(raw_rel)?;
        let normalized = text.replace("\r\n", "\n");
        if is_data_ext(&rel) {
            let dst = dir.join(&rel);
            if let Some(parent) = dst.parent() {
                fs::create_dir_all(parent).map_err(|e| {
                    format!("Cannot stage data file {}: {e}", rel.display())
                })?;
            }
            fs::write(&dst, normalized.as_bytes())
                .map_err(|e| format!("Cannot stage data file {}: {e}", rel.display()))?;
        } else {
            let dst = overlay_root.join(&rel);
            if let Some(parent) = dst.parent() {
                fs::create_dir_all(parent).map_err(|e| {
                    format!("Cannot stage overlay {}: {e}", rel.display())
                })?;
                if matches!(
                    rel.extension().and_then(|s| s.to_str()),
                    Some("vh" | "svh" | "inc")
                ) {
                    push_unique_dir(&mut include_dirs, parent.to_path_buf());
                }
            }
            fs::write(&dst, normalized.as_bytes())
                .map_err(|e| format!("Cannot stage overlay {}: {e}", rel.display()))?;
            staged_overlays.insert(rel, dst);
        }
    }

    // 2b. Stage preload-time included header snapshots (`dir/inc/...`) for isolated sessions.
    let inc_root = dir.join("inc");
    if !adapter.header_snapshots.is_empty() || !adapter.header_include_dirs.is_empty() {
        for (raw_rel, text) in &adapter.header_snapshots {
            let rel = validate_overlay_rel(raw_rel)?;
            let dst = inc_root.join(&rel);
            if let Some(parent) = dst.parent() {
                fs::create_dir_all(parent).map_err(|e| {
                    format!("Cannot stage header snapshot {}: {e}", rel.display())
                })?;
            }
            fs::write(&dst, text.replace("\r\n", "\n").as_bytes())
                .map_err(|e| format!("Cannot stage header snapshot {}: {e}", rel.display()))?;
        }
        for raw_dir in &adapter.header_include_dirs {
            let rel_dir = validate_overlay_rel(raw_dir)?;
            let inc_dir = inc_root.join(&rel_dir);
            fs::create_dir_all(&inc_dir).map_err(|e| {
                format!("Cannot create include snapshot dir {}: {e}", rel_dir.display())
            })?;
            push_unique_dir(&mut include_dirs, inc_dir);
        }
    }

    // 3. Resolve dependency files: prefer preload-time snapshots (coherent clean + dirty),
    // then dirty project overlays, then disk files (surfacing missing files cleanly).
    let snapshot_root = dir.join("snapshot");
    let canon_proj = adapter
        .project_dir
        .as_ref()
        .and_then(|p| fs::canonicalize(p).ok());
    let resolve_dep = |idx: usize, path: &Path| -> Result<PathBuf, String> {
        if let Some(text) = adapter.dep_snapshots.get(path) {
            fs::create_dir_all(&snapshot_root)
                .map_err(|e| format!("Cannot create snapshot directory: {e}"))?;
            let fname = path
                .file_name()
                .map(|n| n.to_string_lossy().to_string())
                .filter(|n| !n.is_empty())
                .unwrap_or_else(|| format!("dep_{idx}.v"));
            let dst = snapshot_root.join(format!("{idx}_{fname}"));
            fs::write(&dst, text.replace("\r\n", "\n").as_bytes())
                .map_err(|e| format!("Cannot stage snapshot for {}: {e}", path.display()))?;
            return Ok(dst);
        }
        if let Some(cp) = canon_proj.as_ref() {
            let canon_path = fs::canonicalize(path).ok().or_else(|| {
                let parent = path.parent()?;
                let name = path.file_name()?;
                Some(fs::canonicalize(parent).ok()?.join(name))
            });
            if let Some(rel) = canon_path
                .as_deref()
                .and_then(|c| c.strip_prefix(cp).ok())
                .and_then(|r| validate_overlay_rel(r).ok())
            {
                if let Some(staged) = staged_overlays.get(&rel) {
                    return Ok(staged.clone());
                }
            }
        }
        if adapter.isolated_snapshot {
            return Err(format!("Missing preload snapshot for source file: {}", path.display()));
        }
        if !path.is_file() {
            return Err(format!("Missing source file: {}", path.display()));
        }
        Ok(path.to_path_buf())
    };

    let mut vhdl_deps: Vec<PathBuf> = Vec::new();
    let mut verilog_files: Vec<PathBuf> = Vec::new();
    let mut orig_dep_parents: Vec<PathBuf> = Vec::new();
    for (idx, path) in adapter.files.iter().enumerate() {
        let resolved = resolve_dep(idx, path)?;
        if !adapter.isolated_snapshot {
            if let Some(parent) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
                push_unique_dir(&mut orig_dep_parents, parent.to_path_buf());
            }
        }
        if Adapter::is_vhdl(&resolved) {
            vhdl_deps.push(resolved);
        } else {
            verilog_files.push(resolved);
        }
    }

    // 4. Write top source & compute topological VHDL dependency order when in VHDL mode.
    let mut vhdl_files: Vec<PathBuf> = Vec::new();
    if adapter.vhdl {
        let top_vhd = dir.join("source.vhd");
        fs::write(&top_vhd, source.replace("\r\n", "\n"))
            .map_err(|e| format!("Cannot write source.vhd: {e}"))?;
        let mut all_vhdl = vhdl_deps;
        all_vhdl.push(top_vhd);
        let mut texts = Vec::with_capacity(all_vhdl.len());
        for p in &all_vhdl {
            let txt = fs::read_to_string(p)
                .map_err(|e| format!("Cannot read VHDL source {}: {e}", p.display()))?;
            texts.push(txt);
        }
        let refs: Vec<&str> = texts.iter().map(String::as_str).collect();
        let order = crate::core::vhdl_order(&refs);
        vhdl_files = order.into_iter().map(|i| all_vhdl[i].clone()).collect();
    } else {
        if !vhdl_deps.is_empty() {
            return Err("Load the VHDL top file first for VHDL dependencies.".into());
        }
        fs::write(dir.join("source.sv"), source.replace("\r\n", "\n"))
            .map_err(|e| format!("Cannot write source.sv: {e}"))?;
    }

    // 5. Write generated panel testbench.
    fs::write(dir.join("panel.sv"), bench).map_err(|e| format!("Cannot write panel.sv: {e}"))?;

    // 6. Include search order: dirty overlays and preload-time header snapshots FIRST, then `src`.
    // In isolated snapshot mode, NEVER pass live `project_dir` or live `orig_dep_parents`.
    push_unique_dir(&mut include_dirs, dir.join("src"));
    if !adapter.isolated_snapshot {
        if let Some(project) = adapter.project_dir.as_ref() {
            push_unique_dir(&mut include_dirs, project.clone());
        }
    }
    for path in &verilog_files {
        if let Some(folder) = path.parent() {
            push_unique_dir(&mut include_dirs, folder.to_path_buf());
        }
    }
    if !adapter.isolated_snapshot {
        for parent in orig_dep_parents {
            push_unique_dir(&mut include_dirs, parent);
        }
    }

    Ok(StagedSession {
        vhdl_files,
        verilog_files,
        include_dirs,
        system_files,
    })
}

impl Session {
    #[cfg(test)]
    fn start(root: &Path, source: &str, bench: &str) -> Result<Self, String> {
        Self::compile(root, source, bench, &Adapter::default())
    }

    #[cfg(test)]
    pub(super) fn compile(root: &Path, source: &str, bench: &str, adapter: &Adapter) -> Result<Self, String> {
        Self::compile_with_cancel(root, source, bench, adapter, &AtomicBool::new(false))
    }

    fn compile_with_cancel(
        root: &Path,
        source: &str,
        bench: &str,
        adapter: &Adapter,
        cancel: &AtomicBool,
    ) -> Result<Self, String> {
        let tc = engine::NativeToolchain::detect(root);
        let simulator = |name| engine::panel_simulator(tc.as_ref(), name);
        let (Some(mut compile), Some(mut runtime)) = (simulator("iverilog"), simulator("vvp")) else {
            return Err("Install Icarus Verilog and put iverilog and vvp on PATH to run a virtual FPGA.".into());
        };
        let id = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        // The wall clock can return the same instant to concurrent panels.
        static NEXT_ID: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let sequence = NEXT_ID.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let folder = std::env::temp_dir().join(format!(
            "fpgaflow-panel-{}-{id}-{sequence}",
            std::process::id()
        ));
        fs::create_dir(&folder).map_err(|e| e.to_string())?;
        let dir = Scratch(folder);
        let staged = stage_session_files(&dir.0, source, bench, adapter)?;
        if adapter.vhdl {
            let mut cmd = simulator("ghdl").ok_or("Install GHDL for VHDL simulation.")?;
            cmd.current_dir(&dir.0)
                .args(["--synth", "--std=08", "--out=verilog"])
                .args(&staged.vhdl_files)
                .args(["-e", &adapter.top]);
            let file = fs::File::create(dir.0.join("source.sv")).map_err(|e| e.to_string())?;
            let result = engine::run_proc_stdout_to(cmd, file, Some(cancel), Some(Duration::from_secs(30)));
            if cancel.load(Ordering::Relaxed) {
                return Err("Cancelled.".into());
            }
            if !result.success() {
                return Err(format!(
                    "GHDL could not synthesize {}. Check the entity and dependency order.\n{}",
                    adapter.top,
                    result.output.chars().take(2000).collect::<String>()
                ));
            }
        }
        compile.current_dir(&dir.0).arg("-g2012");
        for inc in &staged.include_dirs {
            compile.arg("-I").arg(inc);
        }
        compile.args([
            "-s",
            "fpgaflow_panel",
            "-o",
            "panel.vvp",
            "panel.sv",
            "source.sv",
        ]);
        for path in &staged.verilog_files {
            if !matches!(
                path.extension().and_then(|s| s.to_str()),
                Some("vh" | "svh" | "inc")
            ) {
                compile.arg(path);
            }
        }
        compile.args(staged.system_files.iter().map(|name| format!("src/{name}")));
        let mut log = String::new();
        let outcome = engine::run_proc(compile, Some(cancel), Some(Duration::from_secs(15)), &mut |s| {
            if log.len() < 3000 {
                log.push_str(s);
                log.push('\n');
            }
        });
        if cancel.load(Ordering::Relaxed) {
            return Err("Cancelled.".into());
        }
        if !outcome.success() {
            return Err(format!(
                "Cannot compile this panel. Check its ports and syntax.\n{log}"
            ));
        }
        if adapter.custom
            && log
                .lines()
                .any(|s| s.contains("expects") && s.contains("got") && s.contains("bit"))
        {
            return Err(format!(
                "Port widths differ. Check the board selection and the top module.\n{log}"
            ));
        }
        let mut child = runtime
            .current_dir(&dir.0)
            .arg("panel.vvp")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| e.to_string())?;
        let output = child.stdout.take().unwrap();
        // Steps are bounded, and the board reads both after each one.
        let (send, replies) = mpsc::channel();
        let (tx, serial) = mpsc::channel();
        let (events, bus) = mpsc::sync_channel(64);
        let (frames, video) = mpsc::sync_channel(2);
        std::thread::spawn(move || {
            let mut reader = BufReader::new(output);
            loop {
                let mut line = Vec::new();
                match reader.by_ref().take(8192).read_until(b'\n', &mut line) {
                    Ok(0) | Err(_) => break,
                    _ => {}
                }
                if let Some(value) = line.strip_prefix(b"BUS:") {
                    let _ = events.try_send(
                        String::from_utf8_lossy(value)
                            .trim()
                            .chars()
                            .take(140)
                            .collect(),
                    );
                }
                if let Some(value) = line.strip_prefix(b"VIDEO:") {
                    if let Some(pixels) = value.get(..6144).and_then(|s| {
                        s.chunks_exact(2)
                            .map(|pair| {
                                u8::from_str_radix(std::str::from_utf8(pair).ok()?, 16).ok()
                            })
                            .collect::<Option<Vec<_>>>()
                    }) {
                        let _ = frames.try_send(pixels);
                    } else {
                        let _ = events.try_send("Video includes unknown pixels".into());
                    }
                }
                if let Some(value) = line.strip_prefix(b"UART:") {
                    if let Some(byte) = value
                        .get(..2)
                        .and_then(|s| std::str::from_utf8(s).ok())
                        .and_then(|s| u8::from_str_radix(s, 16).ok())
                    {
                        let _ = tx.send(byte);
                    }
                }
                if let Some(value) = line.strip_prefix(b"FPGAFlow:") {
                    if let Some(bits) = value.get(..FRAME) {
                        if bits.iter().all(|ch| b"01xz".contains(ch))
                            && send.send(bits.try_into().unwrap()).is_err()
                        {
                            break;
                        }
                    }
                }
            }
        });
        Ok(Self {
            child,
            replies,
            serial,
            bus,
            video,
            _dir: dir,
        })
    }
    #[cfg(test)]
    fn step(&mut self, n: u32, sw: u16, btn: u16) -> Result<(), String> {
        self.drive(n, sw, btn, 0, None)
    }

    fn drive(
        &mut self,
        n: u32,
        sw: u16,
        btn: u16,
        gpio: u8,
        byte: Option<u8>,
    ) -> Result<(), String> {
        let stream = self.child.stdin.as_mut().ok_or("Simulator input closed.")?;
        writeln!(
            stream,
            "{n} {sw} {btn} {gpio} {}",
            byte.map_or(-1, i32::from)
        )
        .and_then(|_| stream.flush())
        .map_err(|e| e.to_string())
    }
}

pub(super) struct ProjectVirtualLoad {
    pub project_dir: PathBuf,
    pub top_file: PathBuf,
    pub top_text: String,
    pub top_module: chip_planner::HdlModule,
    pub dep_files: Vec<PathBuf>,
    pub dep_snapshots: std::collections::BTreeMap<PathBuf, String>,
    pub overlays: std::collections::BTreeMap<PathBuf, String>,
    pub data_snapshots: std::collections::BTreeMap<PathBuf, Vec<u8>>,
    pub header_snapshots: std::collections::BTreeMap<PathBuf, String>,
    pub header_include_dirs: Vec<PathBuf>,
    pub board: Option<workspace::BoardPreset>,
    pub freq_mhz: f64,
}

pub(super) enum PendingVirtualLoad {
    Project(Box<ProjectVirtualLoad>),
    Demo(Option<workspace::BoardPreset>),
}

pub(super) struct VirtualFpga {
    pub open: bool,
    source: String,
    starting: Option<Receiver<Result<Session, String>>>,
    compile_cancel: Arc<AtomicBool>,
    session: Option<Session>,
    /// Start, clocks and number of the steps that have not been answered.
    pending: Option<(Instant, u32, usize)>,
    next: Instant,
    run: bool,
    step: bool,
    cycles: u64,
    batch: u32,
    sw: u16,
    btn: u16,
    inputs: Option<(u16, u16, u8)>,
    adapter: Adapter,
    gpio: u8,
    tx_byte: u8,
    send: bool,
    bus: std::collections::VecDeque<String>,
    video: Option<egui::TextureHandle>,
    layout: Panel,
    search: String,
    starter: bool,
    serial_text: String,
    packet: Vec<u8>,
    record: bool,
    pub trace: Option<PathBuf>,
    edits: std::collections::HashMap<&'static str, (String, bool, Adapter, bool)>,
    scratch_dirty: bool,
    pending_load: Option<PendingVirtualLoad>,
    pressed: u16,
    led: [u8; FRAME],
    error: String,
    scope: Option<scope::Attached>,
}
impl Default for VirtualFpga {
    fn default() -> Self {
        Self {
            open: false,
            source: DEMO.into(),
            layout: Panel::new(None),
            search: String::new(),
            starter: false,
            serial_text: String::new(),
            packet: Vec::new(),
            record: false,
            trace: None,
            edits: Default::default(),
            scratch_dirty: false,
            pending_load: None,
            pressed: 0,
            starting: None,
            compile_cancel: Arc::new(AtomicBool::new(false)),
            session: None,
            pending: None,
            next: Instant::now(),
            run: false,
            step: false,
            cycles: 0,
            batch: 1,
            sw: 0,
            btn: 0,
            inputs: None,
            adapter: Adapter::default(),
            gpio: 0,
            tx_byte: 65,
            send: false,
            bus: Default::default(),
            video: None,
            led: [b'-'; FRAME],
            error: String::new(),
            scope: None,
        }
    }
}
impl Drop for VirtualFpga {
    fn drop(&mut self) {
        self.shutdown();
    }
}

impl VirtualFpga {
    /// Cancels any background compile and terminates the live simulator process tree.
    pub(super) fn shutdown(&mut self) {
        self.compile_cancel.store(true, Ordering::Relaxed);
        self.starting = None;
        self.session = None;
    }

    pub(super) fn has_scratch_edits(&self) -> bool {
        self.scratch_dirty
            || (!self.adapter.custom && !self.starter && self.source != self.layout.demo())
    }

    pub(super) fn select(&mut self, board: Option<workspace::BoardPreset>) {
        let next = Panel::new(board);
        if self.layout.id() == next.id() {
            return;
        }
        let dirty = self.has_scratch_edits();
        self.reset();
        self.sw = 0;
        self.search.clear();
        if dirty {
            self.edits.insert(
                self.layout.id(),
                (
                    std::mem::take(&mut self.source),
                    self.starter,
                    std::mem::take(&mut self.adapter),
                    true,
                ),
            );
        } else {
            self.edits.remove(self.layout.id());
        }
        self.layout = next;
        self.gpio = 0;
        (self.source, self.starter, self.adapter, self.scratch_dirty) = self
            .edits
            .remove(self.layout.id())
            .unwrap_or_else(|| (self.layout.demo(), false, Adapter::default(), false));
    }

    fn reset(&mut self) {
        self.scope = None;
        self.compile_cancel.store(true, Ordering::Relaxed);
        self.compile_cancel = Arc::new(AtomicBool::new(false));
        self.starting = None;
        self.session = None;
        self.serial_text.clear();
        self.packet.clear();
        self.bus.clear();
        self.video = None;
        self.send = false;
        self.pending = None;
        self.next = Instant::now();
        self.run = false;
        self.step = false;
        self.cycles = 0;
        self.led = [b'-'; FRAME];
        self.inputs = None;
        self.btn = 0;
        self.pressed = 0;
        self.error.clear();
    }
    // Studio uses the project name as the top. CLI starters use "demo".
    // Match the simple module declaration emitted by generate_project_files.
    fn project_top(text: &str) -> Option<&str> {
        let declaration = text
            .lines()
            .find_map(|line| line.trim_start().strip_prefix("module "))?;
        let name = declaration
            .trim_start()
            .split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
            .next()?;
        name.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
            .then_some(name)
    }

    fn uart_enabled(&self) -> bool {
        if self.scope.is_some() {
            return false;
        }
        (self.starter && self.source.contains("uart_tx") && self.source.contains("CLKS_PER_BIT"))
            || self.adapter.maps("uart_tx")
    }

    fn update(&mut self, root: &Path, ctx: &egui::Context) -> Result<(), String> {
        if self.session.is_none() && self.starting.is_none() && (self.run || self.step) {
            let top = if self.starter && self.scope.is_none() {
                Some(
                    Self::project_top(&self.source)
                        .ok_or("Expected a module declaration with clk and led ports.")?,
                )
            } else {
                None
            };
            let (tx, rx) = mpsc::channel();
            self.starting = Some(rx);
            self.compile_cancel.store(true, Ordering::Relaxed);
            self.compile_cancel = Arc::new(AtomicBool::new(false));
            let cancel = Arc::clone(&self.compile_cancel);
            let (source, adapter) = match &self.scope {
                Some(scope) => (scope.source.clone(), scope.adapter.clone()),
                None => (self.source.clone(), self.adapter.clone()),
            };
            let bench = if adapter.custom {
                adapter.bench(&self.layout, self.record)?
            } else {
                self.layout
                    .instrument(top, self.uart_enabled(), self.record)
            };
            let root = root.to_owned();
            std::thread::spawn(move || {
                let _ = tx.send(Session::compile_with_cancel(&root, &source, &bench, &adapter, &cancel));
            });
        }
        let now = Instant::now();
        if let Some(rx) = &self.starting {
            match rx.try_recv() {
                Ok(result) => {
                    self.starting = None;
                    self.session = Some(result?);
                }
                Err(TryRecvError::Empty) => {
                    ctx.request_repaint_after(Duration::from_millis(25));
                    return Ok(());
                }
                Err(_) => return Err("Compiler exited unexpectedly.".into()),
            }
        }
        let Some(session) = &mut self.session else {
            return Ok(());
        };
        for event in session.bus.try_iter() {
            if self.bus.len() == 32 {
                self.bus.pop_front();
            }
            self.bus.push_back(event);
        }
        if let Some(frame) = session.video.try_iter().last() {
            let mut rgb = Vec::with_capacity(frame.len() * 3);
            for pixel in frame {
                let scale = |x: u8| (x as u16 * 255 / 7) as u8;
                rgb.extend([scale(pixel >> 5), scale((pixel >> 2) & 7), (pixel & 3) * 85]);
            }
            let image = egui::ColorImage::from_rgb([64, 48], &rgb);
            if let Some(tex) = &mut self.video {
                tex.set(image, egui::TextureOptions::NEAREST);
            } else {
                self.video =
                    Some(ctx.load_texture("virtual_video", image, egui::TextureOptions::NEAREST));
            }
        }
        if let Some(scope) = &self.scope {
            scope.receive(session.serial.try_iter());
        }
        for byte in session.serial.try_iter() {
            if self.packet.len() < fpgaflow_studio::scope::FRAME_LEN {
                self.packet.push(byte);
            }
            match byte {
                13 => continue,
                10 | 32..=126 => self.serial_text.push(byte as char),
                _ => self.serial_text.push_str(&format!("<{byte:02x}>")),
            }
        }
        if self.serial_text.len() > 2048 {
            self.serial_text.drain(..self.serial_text.len() - 2048);
        }
        // The panel is drawn before this update, so a reply needs one more frame.
        let waited = self.pending.is_some();
        while let Some((t, count, steps)) = self.pending {
            match session.replies.try_recv() {
                Ok(led) => {
                    self.led = led;
                    if steps > 1 {
                        self.pending = Some((t, count, steps - 1));
                        continue;
                    }
                    self.cycles += count as u64;
                    self.pending = None;
                    // Steps that send bytes fill the batch only in part.
                    if let Some(scope) = self.scope.as_mut().filter(|s| count >= s.batch / 2) {
                        scope.adapt(t.elapsed());
                    }
                }
                Err(TryRecvError::Empty) if t.elapsed() < Duration::from_secs(3) => break,
                Err(TryRecvError::Empty) => {
                    return Err("Simulator stopped responding. Check for a zero-delay loop.".into())
                }
                Err(_) => {
                    return Err(
                        "Simulation ended. Remove $finish from the interactive module.".into(),
                    )
                }
            }
        }
        if self.pending.is_none() {
            let change = self.inputs != Some((self.sw, self.btn, self.gpio));
            let mut steps = if self.step {
                vec![(None, 1)]
            } else if let Some(scope) = self.scope.as_ref().filter(|_| self.run) {
                let Some(steps) = scope.step(self.cycles) else {
                    self.reset();
                    return Ok(());
                };
                steps
            } else if self.run && now >= self.next {
                vec![(None, self.batch)]
            } else {
                vec![(None, 0)]
            };
            let count = steps.iter().map(|(_, n)| n).sum::<u32>();
            if count > 0 || change {
                if self.scope.is_none() && count > 0 && std::mem::take(&mut self.send) {
                    steps[0].0 = Some(self.tx_byte);
                }
                let pressed = self.btn | self.pressed;
                for (byte, n) in &steps {
                    session.drive(
                        *n,
                        self.sw ^ low_mask(&self.layout.switches),
                        pressed ^ low_mask(&self.layout.buttons),
                        self.gpio,
                        *byte,
                    )?;
                }
                if count > 0 {
                    self.pressed = 0;
                }
                self.inputs = Some((self.sw, pressed, self.gpio));
                self.pending = Some((now, count, steps.len()));
                if count > 0 {
                    self.next = now + Duration::from_millis(100);
                    self.step = false;
                }
            }
        }
        if self.pending.is_some() || self.run || waited {
            ctx.request_repaint_after(Duration::from_millis(16));
        }
        Ok(())
    }
    fn chooser(&mut self, ui: &mut egui::Ui) {
        let mut selected = self.layout.board;
        ui.horizontal_wrapped(|ui| {
            let size = Vec2::new(275., 320.);
            theme::search_combo(ui, "virtual_board", size, self.layout.name(), &mut self.search, "Search boards or chips", |ui, query| {
                if ui
                    .selectable_label(self.layout.board.is_none(), "Generic FPGA")
                    .clicked()
                {
                    selected = None;
                }
                let query = query.to_lowercase();
                let popular: Vec<_> = workspace::popular_boards().map(|x| x.0).collect();
                let mut boards = workspace::virtual_boards()
                    .filter(|b| {
                        let text = format!("{} {} {} {}", b.id, b.name, b.device, b.package)
                            .to_lowercase();
                        query.split_whitespace().all(|s| text.contains(s))
                    })
                    .collect::<Vec<_>>();
                boards.sort_by_key(|b| {
                    (
                        popular.iter().position(|id| *id == b.board).unwrap_or(99),
                        b.name,
                    )
                });
                for b in boards {
                    if ui
                        .selectable_label(b.id == self.layout.id(), b.name)
                        .on_hover_text(b.summary)
                        .clicked()
                    {
                        selected = Some(*b);
                    }
                }
            });
            if let Some(b) = self.layout.board {
                ui.label(theme::muted(format!(
                    "{}   /   {} MHz   /   CLK {}",
                    b.device,
                    b.clk_mhz,
                    b.clk_n
                        .map_or_else(|| b.clk_pin.to_owned(), |n| format!("{} / {n}", b.clk_pin))
                )));
            }
        });
        if let Some(b) = self.layout.board.filter(|b| b.flow == "simulation") {
            ui.label(theme::small(format!("No hardware build. {}", b.summary)));
        }
        if selected.map(|b| b.id) != self.layout.board.map(|b| b.id) {
            self.select(selected);
        }
        ui.add_space(6.);
    }

    fn display(&self, ui: &mut egui::Ui) {
        if self.layout.anodes.is_empty() || self.starter {
            return;
        }
        let p = pal();
        ui.horizontal(|ui| {
            for i in (0..self.layout.anodes.len()).rev() {
                let (rect, response) = ui.allocate_exact_size(Vec2::new(25., 42.), Sense::hover());
                response.on_hover_text(format!(
                    "an[{i}]  {}   /   seg A-G  {}",
                    self.layout.anodes[i],
                    self.layout.segments.join(" ")
                ));
                let strokes = [
                    (5., 3., 19., 3.),
                    (21., 5., 21., 18.),
                    (21., 23., 21., 36.),
                    (5., 38., 19., 38.),
                    (3., 23., 3., 36.),
                    (3., 5., 3., 18.),
                    (5., 20., 19., 20.),
                ];
                for (j, (x, y, u, v)) in strokes.into_iter().enumerate() {
                    let color = match self.led[FRAME - 1 - 7 * i - j] {
                        b'1' => Color32::from_rgb(248, 92, 64),
                        b'x' | b'z' => p.warning,
                        _ => p.border,
                    };
                    ui.painter().line_segment(
                        [rect.min + Vec2::new(x, y), rect.min + Vec2::new(u, v)],
                        theme::stroke(3., color),
                    );
                }
            }
            ui.label(theme::muted("Active-low scan"));
        });
        ui.add_space(6.);
    }

    fn signals(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        let switches = if self.starter {
            0
        } else {
            self.layout.switches.len()
        };
        let pins = switches.max(self.layout.leds.len());
        let cols = if pins > 8 && ui.available_width() < 16. * 38. {
            8
        } else {
            pins
        };
        let width = (ui.available_width() / cols as f32).min(74.);
        let rows = pins.div_ceil(cols);
        for row in (0..rows).rev() {
            let offset = row * cols;
            let count = cols.min(pins - offset);
            let height = if offset < switches { 104. } else { 47. };
            let (strip, _) =
                ui.allocate_exact_size(Vec2::new(ui.available_width(), height), Sense::hover());
            let left = strip.center().x - width * count as f32 / 2.;
            for (col, bit) in (offset..offset + count).rev().enumerate() {
                let x = left + (col as f32 + 0.5) * width;
                let at = |y| egui::pos2(x, strip.top() + y);
                let label = |pos, text: String| {
                    ui.painter().text(
                        pos,
                        Align2::CENTER_CENTER,
                        text,
                        egui::FontId::monospace(12.),
                        p.text,
                    );
                };
                if let Some(pin) = self.layout.leds.get(bit) {
                    let lit = self.led[15 - bit];
                    let channel = self.layout.rgb.as_bytes().get(bit).copied();
                    let color = match channel {
                        Some(b'R') => Color32::from_rgb(255, 81, 71),
                        Some(b'B') => Color32::from_rgb(70, 157, 255),
                        _ => p.success,
                    };
                    let center = at(14.);
                    let dark = Color32::from_rgb(17, 31, 38);
                    let shade = match lit {
                        b'1' => color,
                        b'0' | b'-' => dark,
                        _ => p.warning,
                    };
                    if lit == b'1' {
                        ui.painter()
                            .circle_filled(center, 12., color.gamma_multiply(0.24));
                    }
                    ui.painter()
                        .circle(center, 7., shade, theme::stroke(1., p.border_strong));
                    let name = match channel {
                        Some(c @ (b'R' | b'G' | b'B')) => (c as char).to_string(),
                        _ if pin.starts_with('Q') && self.layout.board.is_some_and(|b| b.flow == "simulation") => pin.to_string(),
                        _ => format!("L{bit}"),
                    };
                    label(at(33.), name);
                    let area = egui::Rect::from_center_size(at(20.), Vec2::new(width, 40.));
                    let polarity = if self.layout.low() { "low" } else { "high" };
                    ui.interact(area, ui.id().with(("led", bit)), Sense::hover())
                        .on_hover_text(format!(
                            "led[{bit}]  {pin}   /   active {polarity}   /   light {}",
                            lit as char
                        ));
                }
                if bit < switches {
                    let pin = self.layout.switches[bit];
                    let area = egui::Rect::from_center_size(at(72.), Vec2::new(width - 1., 58.));
                    let response = ui
                        .interact(area, ui.id().with(("switch", bit)), Sense::click())
                        .on_hover_cursor(egui::CursorIcon::PointingHand);
                    if response.clicked() {
                        self.sw ^= 1 << bit;
                    }
                    let enabled = self.sw & (1 << bit) != 0;
                    let level = enabled ^ pin.starts_with('!');
                    let edge = if response.hovered() || response.has_focus() {
                        p.accent
                    } else {
                        p.border_strong
                    };
                    let track = egui::Rect::from_center_size(at(63.), Vec2::new(21., 36.));
                    ui.painter().rect(
                        track,
                        4.,
                        Color32::from_rgb(10, 22, 28),
                        theme::stroke(1., edge),
                    );
                    let slider = egui::Rect::from_center_size(
                        at(if enabled { 55. } else { 71. }),
                        Vec2::new(15., 14.),
                    );
                    ui.painter().rect_filled(
                        slider,
                        2.,
                        if enabled {
                            p.success
                        } else {
                            Color32::from_rgb(186, 199, 210)
                        },
                    );
                    ui.painter().hline(
                        slider.left() + 3.0..=slider.right() - 3.0,
                        slider.center().y,
                        theme::stroke(1., Color32::from_gray(90)),
                    );
                    label(at(92.), format!("S{bit}"));
                    response.widget_info(|| {
                        egui::WidgetInfo::selected(
                            egui::WidgetType::Checkbox,
                            true,
                            enabled,
                            format!("Switch {bit}"),
                        )
                    });
                    response.on_hover_text(format!(
                        "sw[{bit}]  {}   /   pin level {}",
                        pin.trim_start_matches('!'),
                        level as u8
                    ));
                }
            }
        }
        self.btn = 0;
        if self.starter {
            return;
        }
        ui.horizontal_wrapped(|ui| {
            for (bit, pin) in self.layout.buttons.iter().enumerate() {
                let label = self
                    .layout
                    .labels
                    .get(bit)
                    .map(|s| s.to_string())
                    .unwrap_or_else(|| format!("B{bit}"));
                let response = ui
                    .add_sized([58., 30.], egui::Button::new(label))
                    .on_hover_text(format!(
                        "btn[{bit}]  {}   /   active {}. Press while paused to advance one clock.",
                        pin.trim_start_matches('!'),
                        if pin.starts_with('!') { "low" } else { "high" }
                    ));
                if response.is_pointer_button_down_on() {
                    self.btn |= 1 << bit;
                }
                if response.clicked() && !self.run {
                    self.pressed |= 1 << bit;
                    self.step = true;
                }
            }
            if switches > 0 {
                ui.monospace(format!("0x{:04X}", self.sw));
                if theme::ghost_button(ui, "", "Clear switches").clicked() {
                    self.sw = 0;
                }
            }
        });
    }

    pub(super) fn set_running(&mut self, running: bool) {
        self.run = running;
        self.step = false;
        self.error.clear();
    }

    pub(super) fn cycles(&self) -> u64 {
        self.cycles
    }

    #[cfg(test)]
    pub(super) fn test_state(&self) -> (&'static str, bool, &str, &str, &[PathBuf], &str) {
        (
            self.layout.id(),
            self.adapter.custom,
            self.adapter.top.as_str(),
            self.adapter.ports.as_str(),
            self.adapter.files.as_slice(),
            self.source.as_str(),
        )
    }

    #[cfg(test)]
    pub(super) fn test_overlays(&self) -> &std::collections::BTreeMap<PathBuf, String> {
        &self.adapter.overlays
    }

    #[cfg(test)]
    pub(super) fn test_dep_snapshots(&self) -> &std::collections::BTreeMap<PathBuf, String> {
        &self.adapter.dep_snapshots
    }

    #[cfg(test)]
    pub(super) fn test_stage_into(&self, dir: &Path) -> Result<Vec<PathBuf>, String> {
        let bench = if self.adapter.custom {
            self.adapter.bench(&self.layout, false)?
        } else {
            self.layout.instrument(None, self.uart_enabled(), false)
        };
        stage_session_files(dir, &self.source, &bench, &self.adapter).map(|s| s.include_dirs)
    }

    #[cfg(test)]
    pub(super) fn test_warnings(&self) -> &[String] {
        &self.adapter.warnings
    }

    #[cfg(test)]
    pub(super) fn test_scratch_state(&self) -> (bool, bool) {
        (self.scratch_dirty, self.pending_load.is_some())
    }

    #[cfg(test)]
    pub(super) fn test_edit_scratch(&mut self, new_source: &str, new_ports: Option<&str>) {
        self.source = new_source.to_string();
        if let Some(p) = new_ports {
            self.adapter.ports = p.to_string();
        }
        self.scratch_dirty = true;
    }

    #[cfg(test)]
    pub(super) fn test_confirm_pending(&mut self, replace: bool) {
        if replace {
            if let Some(pending) = self.pending_load.take() {
                self.apply_pending_load(pending);
            }
        } else {
            self.pending_load = None;
        }
    }

    #[cfg(test)]
    fn test_compile_session(&self, root: &Path) -> Result<Session, String> {
        let bench = if self.adapter.custom {
            self.adapter.bench(&self.layout, false)?
        } else {
            self.layout.instrument(None, self.uart_enabled(), false)
        };
        Session::compile(root, &self.source, &bench, &self.adapter)
    }

    fn panel(&mut self, ui: &mut egui::Ui) {
        let p = pal();
        if let Some(prompt) = self.pending_load.as_ref().map(|pending| match pending {
            PendingVirtualLoad::Project(req) => (
                format!(
                    "Unsaved scratch edits in Virtual FPGA. Replace them with project \"{}\"?",
                    req.top_module.name
                ),
                "Replace with project",
            ),
            PendingVirtualLoad::Demo(_) => (
                "Unsaved scratch edits in Virtual FPGA. Replace them with the default demo?".to_string(),
                "Open demo",
            ),
        }) {
            let mut decision: Option<bool> = None;
            egui::Frame::none()
                .fill(p.surface)
                .stroke(theme::stroke(1., p.warning))
                .rounding(8.)
                .inner_margin(10.)
                .show(ui, |ui| {
                    ui.set_min_width(ui.available_width());
                    ui.horizontal_wrapped(|ui| {
                        ui.label(RichText::new(icon::WARNING).color(p.warning));
                        ui.label(RichText::new(prompt.0).color(p.text));
                    });
                    ui.add_space(6.);
                    ui.horizontal_wrapped(|ui| {
                        if theme::primary_button(ui, "", prompt.1).clicked() {
                            decision = Some(true);
                        }
                        if theme::button(ui, "", "Keep scratch edits").clicked() {
                            decision = Some(false);
                        }
                    });
                });
            ui.add_space(8.);
            match decision {
                Some(true) => {
                    if let Some(pending) = self.pending_load.take() {
                        self.apply_pending_load(pending);
                    }
                }
                Some(false) => {
                    self.pending_load = None;
                }
                None => {}
            }
        }
        self.chooser(ui);
        ui.horizontal_wrapped(|ui| {
            let act = if self.run { "Pause" } else { "Run" };
            if theme::primary_button(ui, "", act).clicked() {
                self.set_running(!self.run);
            }
            if ui.add_enabled(!self.run && !self.step, egui::Button::new("Step  +1")).clicked() {
                self.step = true;
                self.error.clear();
            }
            if theme::button(ui, "", "Reset").clicked() { self.reset(); }
            // A session over the UART runs as fast as it can.
            if self.scope.is_none() {
                egui::ComboBox::from_id_salt("virtual_batch")
                    .selected_text(format!("{} cycles/s",10 * self.batch))
                    .show_ui(ui,|ui| {
                        for n in [1,10,100,1000,10000] {
                            ui.selectable_value(&mut self.batch,n,format!("{} cycles/s",10*n));
                        }
                    }).response.on_hover_text("Target playback speed. LEDs sample the end of each batch. Step advances exactly one clock.");
            }
            let ms = self.cycles() as f64 / self.layout.mhz() / 1e3;
            ui.label(theme::muted(format!("{} cycles, {ms:.3} ms on the board", self.cycles())));
        });
        ui.horizontal_wrapped(|ui| {
            let idle = self.starting.is_none() && self.session.is_none();
            ui.add_enabled(idle, egui::Checkbox::new(&mut self.record,"Record waveform"))
                .on_hover_text("Enable before running. Records internal DUT signals up to about 16 MiB. Reset discards the temporary trace.");
            if self.record {
                let paused = !self.run && self.session.is_some() && self.pending.is_none();
                if ui.add_enabled(paused, egui::Button::new("Save VCD and open")).clicked() {
                    if let Some(path) = rfd::FileDialog::new().set_file_name("board.vcd")
                        .add_filter("Waveform", &["vcd"]).save_file() {
                        let src = self.session.as_ref().unwrap()._dir.0.join("capture.vcd");
                        match fs::copy(src,&path) {
                            Ok(_) => {
                                self.trace = Some(path);
                                self.open = false;
                                self.reset();
                            }
                            Err(e) => self.error = e.to_string(),
                        }
                    }
                }
                if !paused { ui.label(theme::muted("Run, then pause to save")); }
            }
        });
        ui.add_space(10.);
        egui::Frame::none()
            .fill(p.surface)
            .stroke(theme::stroke(1., p.border))
            .rounding(10.)
            .inner_margin(14.)
            .show(ui, |ui| {
                ui.set_min_width(ui.available_width());
                ui.horizontal_wrapped(|ui| {
                    let (name, color) = if self.starting.is_some() {
                        ("Compiling", p.warning)
                    } else if self.run {
                        ("Running", p.success)
                    } else if self.session.is_some() {
                        ("Paused", p.accent)
                    } else {
                        ("Ready", p.text_muted)
                    };
                    theme::dot(ui, color, 4.);
                    ui.label(theme::strong(name));
                    ui.label(theme::muted("Icarus Verilog  /  Simulation only"));
                    if self.layout.low() {
                        ui.label(theme::muted("Active-low LEDs"));
                    }
                });
                ui.add_space(8.);
                self.display(ui);
                self.signals(ui);
            });
        ui.add_space(6.);
        // Rows above the source stay when it changes, or the box would jump away from the mouse.
        if self.source != self.layout.demo() && !self.starter && self.scope.is_none() {
            ui.label(theme::small("Run or step your own source."));
        } else if !self.starter && self.scope.is_none() {
            let mut help = String::from("Run or step the counter.");
            if !self.layout.switches.is_empty() {
                help.push_str(" Switches flip bits.");
            }
            for (bit, action) in ["clears", "holds"]
                .iter()
                .enumerate()
                .take(self.layout.buttons.len())
            {
                let label = self
                    .layout
                    .labels
                    .get(bit)
                    .map(|s| s.to_string())
                    .unwrap_or_else(|| format!("B{bit}"));
                help += &format!(" {label} {action}.");
            }
            ui.label(theme::small(help));
        }
        self.instruments(ui);
        if self.uart_enabled() {
            ui.horizontal(|ui| {
                ui.label(theme::strong("UART TX   8N1"));
                if ui.small_button("Clear").clicked() {
                    self.serial_text.clear();
                    self.packet.clear();
                }
                if self.packet.starts_with(b"FFS1")
                    && self.packet.len() == fpgaflow_studio::scope::FRAME_LEN
                {
                    if let Err(e) = fpgaflow_studio::scope::to_vcd(&self.packet) {
                        ui.colored_label(p.danger, e);
                    } else if ui.small_button("Save capture and open").clicked() {
                        if let Some(path) = rfd::FileDialog::new()
                            .set_file_name("capture.ffs")
                            .add_filter("LogicRook capture", &["ffs"])
                            .save_file()
                        {
                            match fs::write(&path, &self.packet) {
                                Ok(()) => {
                                    self.trace = Some(path);
                                    self.open = false;
                                    self.reset();
                                }
                                Err(e) => self.error = e.to_string(),
                            }
                        }
                    }
                }
            });
            egui::ScrollArea::vertical()
                .max_height(76.)
                .auto_shrink([true, false])
                .id_salt("virtual_uart")
                .stick_to_bottom(true)
                .show(ui, |ui| {
                    if self.serial_text.is_empty() {
                        ui.label(theme::small(
                            "Waiting for a byte. For the Hello project choose 100000 cycles/s.",
                        ));
                    } else {
                        ui.monospace(&self.serial_text);
                    }
                });
        }
        if !self.error.is_empty() {
            ui.colored_label(p.danger, &self.error);
        }
        ui.add_space(10.);
        ui.horizontal_wrapped(|ui| {
            theme::section_label(
                ui,
                if self.adapter.vhdl {
                    "VHDL source"
                } else {
                    "Verilog source"
                },
            );
            if theme::button(ui, "", "Load file").clicked() {
                if let Some(path) = rfd::FileDialog::new()
                    .add_filter("HDL", &["sv", "v", "vhd", "vhdl"])
                    .pick_file()
                {
                    match fs::read_to_string(&path) {
                        Ok(text) => self.load_top(&path, text),
                        Err(err) => self.error = err.to_string(),
                    }
                }
            }
            if theme::button(ui, "", "Save copy").clicked() {
                if let Some(path) = rfd::FileDialog::new()
                    .set_file_name(if self.adapter.vhdl {
                        format!("{}.vhd", self.adapter.top)
                    } else {
                        format!(
                            "{}.v",
                            Self::project_top(&self.source).unwrap_or("virtual_top")
                        )
                    })
                    .save_file()
                {
                    if let Err(err) = fs::write(path, &self.source) {
                        self.error = err.to_string();
                    }
                }
            }
            if theme::ghost_button(ui, "", "Restore demo").clicked() {
                self.reset();
                self.adapter = Adapter::default();
                self.source = self.layout.demo();
                self.starter = false;
                self.sw = 0;
                self.scratch_dirty = false;
                self.pending_load = None;
            }
        });
        self.connections(ui);
        let ports = self
            .layout
            .ports()
            .iter()
            .map(|(key, n, _)| {
                if *n == 1 {
                    key.to_string()
                } else {
                    format!("{key}[{}:0]", n - 1)
                }
            })
            .collect::<Vec<_>>()
            .join(", ");
        ui.label(theme::small(if self.adapter.custom {format!("Panel signals  {ports}. rst and rst_n pulse for one startup clock.")} else if self.starter { format!("Project top with clk and led[{}:0]. Use the matching board. Lower DIV_BITS in this scratch copy for faster blinking.", self.layout.leds.len()-1) } else { format!("virtual_top with {ports}. Editing resets the simulator.") }));
        egui::ScrollArea::vertical()
            .max_height(300.)
            .id_salt("virtual_editor")
            .show(ui, |ui| {
                if ui
                    .add(
                        // An edit can remove or add rows above. Automatic ids
                        // then change and the field would lose the keyboard.
                        egui::TextEdit::multiline(&mut self.source)
                            .id_salt("virtual_source")
                            .code_editor()
                            .desired_width(f32::INFINITY)
                            .desired_rows(13),
                    )
                    .changed()
                {
                    // The message stays readable during the repair. The next run clears it.
                    let error = std::mem::take(&mut self.error);
                    self.reset();
                    self.error = error;
                    self.scratch_dirty = true;
                }
            });
        ui.label(theme::small(
            "Run only trusted HDL. Save a copy to keep edits after closing Studio.",
        ));
    }

    /// Runs the analyzer's board while the window is closed. Returns why it stopped.
    pub(super) fn run_hidden(&mut self, ctx: &egui::Context, root: &Path) -> Option<String> {
        if self.open || self.scope.is_none() {
            return None;
        }
        let error = self.update(root, ctx).err()?;
        self.reset();
        Some(error)
    }

    pub fn show(&mut self, ctx: &egui::Context, root: &Path) {
        if !self.open {
            return;
        }
        let mut open = true;
        let shown = egui::Window::new("Virtual FPGA")
            .open(&mut open)
            .default_width(720.)
            .default_height(710.)
            .min_width(370.)
            .vscroll(true)
            .collapsible(false)
            .show(ctx, |ui| self.panel(ui));
        if !open {
            // The analyzer keeps its board without this window.
            if self.scope.is_none() {
                self.reset();
            }
            self.open = false;
        } else if shown.is_some() {
            if let Err(e) = self.update(root, ctx) {
                self.reset();
                self.error = e;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn closing_a_simulator_does_not_hold_up_the_window() {
        let close = || {
            // A program that would go on for ten seconds.
            let (program, args): (_, &[&str]) =
                if cfg!(windows) { ("ping", &["-n", "10", "127.0.0.1"]) } else { ("sleep", &["10"]) };
            let child = std::process::Command::new(program).args(args).stdin(Stdio::piped()).stdout(Stdio::null()).spawn().unwrap();
            let session = Session {
                child,
                replies: mpsc::channel().1,
                serial: mpsc::channel().1,
                bus: mpsc::channel().1,
                video: mpsc::channel().1,
                _dir: Scratch(engine::new_run_dir("virtual_close").unwrap()),
            };
            let start = Instant::now();
            drop(session);
            start.elapsed()
        };
        // The fastest of three, because other tests run at the same time.
        let fastest = (0..3).map(|_| close()).min().unwrap();
        assert!(fastest < Duration::from_millis(150), "{fastest:?}");
    }

    #[test]
    fn starts_with_an_unclocked_demo() {
        let demo = VirtualFpga::default();
        assert!(!demo.run && !demo.open && demo.session.is_none());
        assert_eq!(demo.cycles, 0);
    }
    /// Clicks into the field that shows `field` and types "abc", one key per frame.
    fn type_abc(simulator: &mut VirtualFpga, field: &str) {
        fn find(shape: &egui::Shape, field: &str) -> Option<egui::Rect> {
            match shape {
                egui::Shape::Vec(shapes) => shapes.iter().find_map(|s| find(s, field)),
                egui::Shape::Text(t) if t.galley.text() == field => Some(t.visual_bounding_rect()),
                _ => None,
            }
        }
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut draw = |events| {
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1000., 2400.))),
                events,
                ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| simulator.panel(ui));
            })
        };
        draw(vec![]);
        let shapes = draw(vec![]).shapes;
        let pos = shapes.iter().find_map(|s| find(&s.shape, field)).expect("the field is visible").center();
        for pressed in [true, false] {
            let click = egui::Event::PointerButton {
                pos, pressed, button: egui::PointerButton::Primary, modifiers: Default::default(),
            };
            draw(vec![egui::Event::PointerMoved(pos), click]);
        }
        for key in ["a", "b", "c"] {
            draw(vec![egui::Event::Text(key.into())]);
        }
    }

    #[test]
    fn typing_in_the_demo_source_keeps_the_focus() {
        // The first edit changes the help line above the editor.
        let mut simulator = VirtualFpga::default();
        type_abc(&mut simulator, DEMO);
        assert!(simulator.source.contains("abc"), "{}", simulator.source);
    }

    #[test]
    fn typing_after_a_compile_error_keeps_the_focus() {
        // The message above the editor stays until the next run.
        let mut simulator = VirtualFpga::default();
        simulator.source = "module virtual_top; endmodule".into();
        simulator.error = "syntax error".into();
        type_abc(&mut simulator, "module virtual_top; endmodule");
        assert!(simulator.source.contains("abc"), "{}", simulator.source);
        assert_eq!(simulator.error, "syntax error");
        simulator.set_running(true);
        assert!(simulator.error.is_empty());
    }

    fn texts(output: egui::FullOutput) -> Vec<(String, egui::Rect)> {
        output.shapes.into_iter().filter_map(|s| match s.shape {
            egui::Shape::Text(t) => Some((t.galley.text().to_owned(), t.visual_bounding_rect())),
            _ => None,
        }).collect()
    }

    /// egui drags the scrolled content behind a button by the whole movement of the frame with the press.
    #[test]
    fn quick_clicks_on_step_do_not_move_the_window() {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut simulator = VirtualFpga::default();
        simulator.open = true;
        // The first step still waits for the simulator.
        let (_compiler, waiting) = mpsc::channel();
        simulator.starting = Some(waiting);
        let mut presses = widgets::PressQueue::default();
        let mut draw = |simulator: &mut VirtualFpga, mut events: Vec<egui::Event>| {
            presses.feed(&mut events);
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1000., 560.))),
                events, ..Default::default()
            };
            let all = texts(ctx.run(input, |ctx| simulator.show(ctx, Path::new(""))));
            all.into_iter().find(|(text, _)| text == "Step  +1").map(|(_, rect)| rect)
        };
        for _ in 0..3 { draw(&mut simulator, vec![]); }
        let button = draw(&mut simulator, vec![]).expect("the button is visible");
        for click in 0..3 {
            // The way to the button and the press arrive in the same slow frame.
            draw(&mut simulator, vec![egui::Event::PointerMoved(button.center() + Vec2::new(-40., 30.))]);
            for pressed in [true, false] {
                draw(&mut simulator, vec![egui::Event::PointerMoved(button.center()), egui::Event::PointerButton {
                    pos: button.center(), pressed, button: egui::PointerButton::Primary, modifiers: Default::default(),
                }]);
            }
            assert_eq!(draw(&mut simulator, vec![]), Some(button), "after click {click}");
            assert!(simulator.step, "the click itself still counts");
        }
    }

    #[test]
    fn an_edit_does_not_move_the_source_box() {
        let mut failed = VirtualFpga::default();
        failed.source = "module virtual_top; endmodule".into();
        failed.error = "syntax error".into();
        let mut serial = VirtualFpga::default();
        serial.adapter.custom = true;
        serial.adapter.ports = "clk uart_tx".into();
        serial.source = "module hello; endmodule".into();
        serial.serial_text = "Hello\nHello\nHello\n".into();
        for (name, mut simulator) in [("demo", VirtualFpga::default()), ("error", failed), ("serial", serial)] {
            let ctx = egui::Context::default();
            theme::install_fonts(&ctx);
            let source = simulator.source.clone();
            let mut draw = |events| {
                let input = egui::RawInput {
                    screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1000., 2400.))),
                    events, ..Default::default()
                };
                texts(ctx.run(input, |ctx| {
                    egui::CentralPanel::default().show(ctx, |ui| simulator.panel(ui));
                }))
            };
            draw(vec![]);
            let before = draw(vec![]).into_iter().find(|(text, _)| *text == source).expect("the source").1;
            for pressed in [true, false] {
                draw(vec![egui::Event::PointerMoved(before.center()), egui::Event::PointerButton {
                    pos: before.center(), pressed, button: egui::PointerButton::Primary, modifiers: Default::default(),
                }]);
            }
            draw(vec![egui::Event::Text("abc".into())]);
            let after = draw(vec![]).into_iter().find(|(text, _)| text.contains("abc")).expect("the edit").1;
            assert_eq!(after.top(), before.top(), "{name}");
        }
    }

    #[test]
    fn typing_custom_ports_keeps_the_focus() {
        let custom = || {
            let mut simulator = VirtualFpga::default();
            simulator.adapter.custom = true;
            simulator.adapter.top = "blink_top".into();
            simulator.adapter.ports = "clk led=lights".into();
            simulator.error = "syntax error".into();
            simulator
        };
        let mut simulator = custom();
        type_abc(&mut simulator, "blink_top");
        assert!(simulator.adapter.top.contains("abc"), "{}", simulator.adapter.top);
        let mut simulator = custom();
        type_abc(&mut simulator, "clk led=lights");
        assert!(simulator.adapter.ports.contains("abc"), "{}", simulator.adapter.ports);
    }

    #[test]
    fn the_board_search_accepts_clicks_and_text() {
        let mut simulator = VirtualFpga::default();
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let draw = |simulator: &mut VirtualFpga, events| -> Vec<(String, egui::Rect)> {
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1000., 900.))),
                events,
                ..Default::default()
            };
            let output = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| simulator.chooser(ui));
            });
            output.shapes.into_iter().filter_map(|s| match s.shape {
                egui::Shape::Text(t) if s.clip_rect.contains_rect(t.visual_bounding_rect()) => {
                    Some((t.galley.text().to_owned(), t.visual_bounding_rect()))
                }
                _ => None,
            }).collect()
        };
        let click = |simulator: &mut VirtualFpga, label: &str| {
            for _ in 0..2 { draw(simulator, vec![]); }
            let texts = draw(simulator, vec![]);
            let pos = texts.iter().rev().find(|(s, _)| s == label)
                .unwrap_or_else(|| panic!("{label} is not visible in {texts:?}")).1.center();
            for pressed in [true, false] {
                draw(simulator, vec![egui::Event::PointerMoved(pos), egui::Event::PointerButton {
                    pos, pressed, button: egui::PointerButton::Primary, modifiers: Default::default(),
                }]);
            }
            draw(simulator, vec![egui::Event::Text(if label.starts_with("Search") { "basys".into() } else { String::new() })]);
            draw(simulator, vec![]);
            draw(simulator, vec![]).into_iter().map(|(s, _)| s).collect::<Vec<_>>()
        };
        click(&mut simulator, "Generic FPGA");
        let texts = click(&mut simulator, "Search boards or chips");
        assert_eq!(simulator.search, "basys");
        assert!(texts.iter().any(|s| s == "Digilent Basys 3 (OpenXC7)"), "{texts:?}");
        assert!(!texts.iter().any(|s| s.contains("iCEstick")), "{texts:?}");
        let texts = click(&mut simulator, "Digilent Basys 3 (OpenXC7)");
        assert_eq!(simulator.layout.id(), "basys3");
        assert_eq!(texts.iter().filter(|s| *s == "Digilent Basys 3 (OpenXC7)").count(), 1, "the list stays open: {texts:?}");
        // The next search starts from the full list.
        let texts = click(&mut simulator, "Digilent Basys 3 (OpenXC7)");
        assert!(texts.iter().any(|s| s == "Search boards or chips"), "{texts:?}");
    }

    /// The app sleeps when no frame is requested, so the last frame must show the result of a step.
    #[test]
    #[ignore = "requires the native Icarus toolchain"]
    fn the_first_step_is_drawn_without_another_event() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        let mut simulator = VirtualFpga::default();
        simulator.open = true;
        simulator.step = true;
        let start = Instant::now();
        let texts = loop {
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1000., 900.))),
                time: Some(start.elapsed().as_secs_f64()),
                ..Default::default()
            };
            let output = ctx.run(input, |ctx| simulator.show(ctx, root));
            assert!(start.elapsed() < Duration::from_secs(20), "the simulator does not finish");
            let wait = output.viewport_output[&egui::ViewportId::ROOT].repaint_delay;
            if wait > Duration::from_secs(5) {
                break output.shapes.into_iter().filter_map(|s| match s.shape {
                    egui::Shape::Text(t) => Some(t.galley.text().to_owned()),
                    _ => None,
                }).collect::<Vec<_>>();
            }
            std::thread::sleep(wait);
        };
        assert_eq!(simulator.cycles, 1);
        assert!(texts.iter().any(|s| s.starts_with("1 cycles")), "{texts:?}");
    }

    #[test]
    #[ignore = "requires the native Icarus toolchain"]
    fn interactive_verilog() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let bench = Panel::new(None).bench(false);
        let mut session = Session::start(root, DEMO, &bench).unwrap();
        for (n, sw, btn, bits) in [
            (1, 0, 0, b"00000001"),
            (0, 128, 0, b"10000001"),
            (100, 1, 2, b"00000000"),
            (1, 0, 1, b"00000000"),
            (255, 0, 0, b"11111111"),
        ] {
            session.step(n, sw, btn).unwrap();
            assert_eq!(
                &session
                    .replies
                    .recv_timeout(Duration::from_secs(2))
                    .unwrap()[8..16],
                bits
            );
        }
        let path = session._dir.0.clone();
        drop(session);
        assert!(!path.exists());
        assert!(Session::start(root, "module unrelated; endmodule", &bench).is_err());
    }

    fn exercise(session: &mut Session, n: u32, sw: u16, btn: u16) -> [u8; FRAME] {
        session.step(n, sw, btn).unwrap();
        session
            .replies
            .recv_timeout(Duration::from_secs(3))
            .unwrap()
    }

    #[test]
    fn profiles_are_consistent_and_edits_survive_switching_boards() {
        let mut simulator = VirtualFpga::default();
        let mut ids = std::collections::HashSet::new();
        for (key, _, _) in workspace::popular_boards() {
            assert!(workspace::virtual_boards().any(|b| b.board == key), "{key}");
        }
        for b in workspace::virtual_boards() {
            let p = Panel::new(Some(*b));
            assert!(ids.insert(b.id));
            assert_eq!(b.flow == "simulation", !workspace::BOARD_PRESETS.iter().any(|h| h.id == b.id));
            assert!((1..=16).contains(&p.leds.len()));
            assert!(p.buttons.len() <= 16 && p.switches.len() <= 16);
            assert!(p.labels.is_empty() || p.labels.len() == p.buttons.len());
            assert!(
                p.segments.is_empty() && p.anodes.is_empty()
                    || (p.segments.len() == 7 && [4, 8].contains(&p.anodes.len()))
            );
            let mut seen = std::collections::HashSet::new();
            seen.insert(b.clk_pin);
            if let Some(pin) = b.clk_n {
                assert!(seen.insert(pin));
            }
            for pin in p
                .leds
                .iter()
                .chain(&p.switches)
                .chain(&p.buttons)
                .chain(&p.segments)
                .chain(&p.anodes)
            {
                assert!(
                    seen.insert(pin.trim_start_matches('!')),
                    "duplicate {pin} {}",
                    b.id
                );
            }
            simulator.select(Some(*b));
            simulator.source = format!("draft {}", b.id);
        }
        for row in include_str!("../../lib/virtual_io.tsv").lines().skip(1) {
            for id in row.split('\t').next().unwrap().split(',') {
                assert!(ids.contains(id));
            }
        }
        for b in workspace::virtual_boards() {
            simulator.select(Some(*b));
            assert_eq!(simulator.source, format!("draft {}", b.id));
        }
    }

    #[test]
    #[ignore = "requires the native Icarus toolchain"]
    fn all_virtual_boards() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        for b in workspace::virtual_boards() {
            let panel = Panel::new(Some(*b));
            let mut session = Session::start(root, &panel.demo(), &panel.bench(false))
                .unwrap_or_else(|e| panic!("{} {e}", b.id));
            let sw = low_mask(&panel.switches);
            let btn = low_mask(&panel.buttons);
            let frame = exercise(&mut session, 1, sw, btn);
            assert_eq!(&frame[..16], b"0000000000000001", "{}", b.id);
            if !panel.anodes.is_empty() {
                assert_eq!(&frame[FRAME - 7..], b"0000110", "{} glyph 1", b.id);
            }
            if !panel.switches.is_empty() {
                let bit = 1 << (panel.switches.len().min(panel.leds.len()) - 1);
                let frame = exercise(&mut session, 0, sw ^ bit, btn);
                assert_eq!(
                    &frame[..16],
                    format!("{:016b}", bit ^ 1).as_bytes(),
                    "{} sw",
                    b.id
                );
            }
            if !panel.buttons.is_empty() {
                let frame = exercise(&mut session, 1, sw, btn ^ 1);
                assert_eq!(&frame[..16], b"0000000000000000", "{} clear", b.id);
            }
            if panel.buttons.len() > 1 {
                let frame = exercise(&mut session, 1, sw, btn ^ 2);
                assert_eq!(&frame[..16], b"0000000000000000", "{} hold", b.id);
            }
            if b.flow == "simulation" {
                continue;
            }
            let files = workspace::generate_project_files(
                "demo",
                &b.target(),
                workspace::ProjectTemplate::Blinky,
                workspace::ProjectLang::Verilog,
            );
            let (_, source) = files.iter().find(|(name, _)| name == "demo.v").unwrap();
            let mut starter = Session::start(root, source, &panel.bench(true)).unwrap();
            let frame = exercise(&mut starter, 20, 0, 0);
            assert_eq!(&frame[..16], b"0000000000000000", "{} project", b.id);
        }
    }

    #[test]
    #[ignore = "requires the native Icarus toolchain"]
    fn serial_monitor_and_recording() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        for id in ["tang9", "basys3", "icestick"] {
            let b = workspace::BOARD_PRESETS
                .iter()
                .find(|b| b.id == id)
                .unwrap();
            let panel = Panel::new(Some(*b));
            let files = workspace::generate_project_files(
                "my_serial_project",
                &b.target(),
                workspace::ProjectTemplate::UartHello,
                workspace::ProjectLang::Verilog,
            );
            let (_, source) = files
                .iter()
                .find(|(name, _)| name == "my_serial_project.v")
                .unwrap();
            let mut session = Session::start(
                root,
                source,
                &panel.instrument(VirtualFpga::project_top(source), true, true),
            )
            .unwrap();
            let cycles = (b.clk_mhz * 1e6 / 115200.).round() as u32;
            exercise(&mut session, cycles * 75 + 30, 0, 0);
            assert_eq!(
                session.serial.try_iter().take(7).collect::<Vec<_>>(),
                b"Hello\r\n",
                "{id}"
            );
            let vcd = fs::read_to_string(session._dir.0.join("capture.vcd")).unwrap();
            assert!(vcd.contains("uart_tx") && vcd.contains("$enddefinitions"));
        }
    }
}
