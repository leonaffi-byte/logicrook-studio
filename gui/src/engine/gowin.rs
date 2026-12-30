// SPDX-License-Identifier: MPL-2.0
//! Gowin parts and external OSS CAD Suite integration. A printed part
//! number is not always unique across silicon revisions.
use super::*;

mod bitstream;
mod bsram;
pub(super) mod comparison;
mod cst;
pub(super) mod dsp;
pub(super) mod logic;
mod lut;
pub(super) use lut::map as map_luts;
mod netlist;
pub(super) use bitstream::check as check_untimed_image;
pub(super) use cst::{prepare, validate_io};
mod pads;
pub(super) use pads::{check_pads, package_metrics};
pub use cst::{parse, write};
pub(super) use netlist::{prepare_netlist, reference};

pub struct Tools {
    pub root: PathBuf,
    pub pnr: PathBuf,
    pub pack: PathBuf,
    chip: PathBuf,
    gw1n2: bool,
    native: bool,
}

pub fn root(tc: &NativeToolchain) -> PathBuf {
    root_with(
        std::env::var_os("FPGAFLOW_GOWIN"),
        crate::packs::resolve_pack_dir(crate::packs::ToolPack::Gowin),
        &tc.root,
        std::env::var_os("LOCALAPPDATA").map(PathBuf::from),
        &crate::packs::system_path_dirs(),
    )
}

pub(crate) fn root_with(
    env_val: Option<std::ffi::OsString>,
    pack_dir: Option<PathBuf>,
    tc_root: &Path,
    local_app_data: Option<PathBuf>,
    path_dirs: &[PathBuf],
) -> PathBuf {
    if let Some(v) = env_val.filter(|v| !v.is_empty()) {
        return crate::packs::trusted_env_dir_path(&PathBuf::from(v)).unwrap_or_default();
    }
    pack_dir
        .and_then(|p| crate::packs::trusted_env_dir_path(&p))
        .or_else(|| {
            fs::read_to_string(tc_root.join("gowin.path"))
                .ok()
                .filter(|s| !s.trim().is_empty())
                .map(|s| PathBuf::from(s.trim()))
                .and_then(|p| crate::packs::trusted_env_dir_path(&p))
        })
        .or_else(|| {
            let local = tc_root.join("oss-cad-suite");
            crate::packs::trusted_env_dir_path(&local)
        })
        .or_else(|| {
            let base = local_app_data.filter(|p| crate::chipdb::is_trusted_absolute_env_path(p))?;
            let path = base.join("LogicRook/OSS-2026-12-13/oss-cad-suite");
            crate::packs::trusted_env_dir_path(&path)
        })
        .or_else(|| {
            crate::packs::find_prefix_in_path_dirs("nextpnr-himbaechel", path_dirs, |p| {
                crate::packs::validate_pack_dir(crate::packs::ToolPack::Gowin, p).is_ok()
            })
        })
        .unwrap_or_else(|| {
            if tc_root.is_absolute() {
                tc_root.join("oss-cad-suite")
            } else {
                PathBuf::new()
            }
        })
}

pub(super) fn exact_grade_router(base: &Path) -> Option<PathBuf> {
    installed_router(base, false, false)
}

pub(super) fn installed_router(base: &Path, area: bool, untimed: bool) -> Option<PathBuf> {
    use crate::chipdb::sha256_hex;
    let folder = base.join(if area { "gowin-area" } else { "gowin-router" });
    let file = folder.join(format!("fpgaflow-gowin{}", std::env::consts::EXE_SUFFIX));
    let build: Value = serde_json::from_slice(&fs::read(folder.join("build.json")).ok()?).ok()?;
    let patch = include_bytes!("../../../patches/nextpnr-gowin/0001-exact-speed-grades.patch");
    let paired = include_bytes!("../../../patches/nextpnr-gowin/0002-alu-registers.patch");
    let untimed_patch = include_bytes!("../../../patches/nextpnr-gowin/0005-untimed-parts.patch");
    if untimed && build["patches"]["0005-untimed-parts.patch"] != sha256_hex(untimed_patch) {
        return None;
    }
    if area && build["patches"]["0002-alu-registers.patch"] != sha256_hex(paired) {
        return None;
    }
    let bytes = fs::read(&file).ok()?;
    (!bytes.is_empty()
        && build["nextpnr"] == "43d068fb38303d5b03f6c03e438f70b33508784c"
        && build["patches"]["0001-exact-speed-grades.patch"] == sha256_hex(patch)
        && build["sha256"] == sha256_hex(&bytes))
        .then_some(file)
}

pub(super) fn local_graph_dir(die: &str) -> Option<&'static str> {
    match die {
        "GW1N-1" => Some("gowin-gw1n-1"),
        "GW1NZ-1" => Some("gowin-gw1nz-1"),
        "GW5AT-60B" => Some("gowin-gw5at-60b"),
        "GW5AST-138C" => Some("gowin-gw5ast-138c"),
        "GW1N-2" => Some("gowin-1p5"),
        "GW1N-4" => Some("gowin-gw1n-4"),
        "GW1N-9" => Some("gowin-gw1n-9"),
        "GW1N-9C" => Some("gowin-gw1n-9c"),
        "GW1NS-4" => Some("gowin-gw1ns-4"),
        "GW2A-18" => Some("gowin-gw2a-18"),
        "GW2A-18C" => Some("gowin-gw2a-18c"),
        "GW5A-25A" => Some("gowin-25a"),
        _ => None,
    }
}

fn local_graph(base: &Path, die: &str) -> Option<PathBuf> {
    let (folder, patch, data): (&str, &[u8], &str) = match die {
        "GW1N-1" => ("gowin-gw1n-1", b"",
            "03ab444e93ce82d052613cf0bc0c5a1633256d7c12d499b36db7eebee5cd9e0d"),
        "GW1NZ-1" => ("gowin-gw1nz-1", b"",
            "aa7373176755fc2be6063696f8b4aa45640888cdff78bfabc5ce7cc878451f0c"),
        "GW5AT-60B" => ("gowin-gw5at-60b", b"",
            "30e6994dbd02d251ca484f40bfd52c6075e094d314d4b42cadca3f0be5bc062d"),
        "GW5AST-138C" => ("gowin-gw5ast-138c", b"",
            "773c210c0fe7a0ca86e94bfc2741c945bc4b2545b324ee9c5f380ee0b6051f0a"),
        "GW1N-2" => (
            "gowin-1p5",
            include_bytes!("../../../patches/nextpnr-gowin/0003-gw1n2-no-pll.patch"),
            "01221aeb7e740bb049a01fdae736b478572e83b61a59f6fcffc8cbeea75de272",
        ),
        "GW1N-4" => (
            "gowin-gw1n-4",
            include_bytes!("../../../patches/nextpnr-gowin/0008-multiplier-delays.patch"),
            "8e6c3f0b5c6500ce9efeff85dc1673b35bca26095b79504fad754937d29ed5e8",
        ),
        "GW1N-9" => (
            "gowin-gw1n-9",
            include_bytes!("../../../patches/nextpnr-gowin/0008-multiplier-delays.patch"),
            "34b3502afe449eae94016a05530ddad8d0ebb1e5cf30efff56df09089156c89c",
        ),
        "GW1N-9C" => (
            "gowin-gw1n-9c",
            include_bytes!("../../../patches/nextpnr-gowin/0008-multiplier-delays.patch"),
            "6d710e21f8c4951171c1d3756005f65ee993338d6a9ebca8484536b09563c5ea",
        ),
        "GW1NS-4" => (
            "gowin-gw1ns-4",
            include_bytes!("../../../patches/nextpnr-gowin/0008-multiplier-delays.patch"),
            "289069454592955499cdf56c40c669b7e9c1dc6deb0ad9dbdc96fe9e596af666",
        ),
        "GW2A-18" => (
            "gowin-gw2a-18",
            include_bytes!("../../../patches/nextpnr-gowin/0008-multiplier-delays.patch"),
            "c69a4d3f6bc18262a563f6388b6b8bd460b09bfd2a965e63e319514ef70911d8",
        ),
        "GW2A-18C" => (
            "gowin-gw2a-18c",
            include_bytes!("../../../patches/nextpnr-gowin/0008-multiplier-delays.patch"),
            "4dee42d2f11ba156734b675a79054ee9c6c256e1ae55e11dd15c7caff427ec07",
        ),
        "GW5A-25A" => (
            "gowin-25a",
            include_bytes!("../../../patches/nextpnr-gowin/0004-product-delays.patch"),
            "6d58b199e90b357bd315267b1166e87d32262c834a47a810d31444a446f20090",
        ),
        _ => return None,
    };
    let directory = base.join(folder);
    let graph = directory.join(format!("chipdb-{die}.bin"));
    let record: Value = serde_json::from_slice(&fs::read(directory.join("build.json")).ok()?).ok()?;
    (record["nextpnr"] == "43d068fb38303d5b03f6c03e438f70b33508784c"
        && record["apicula"] == data
        && if patch.is_empty() { record.get("patch") == Some(&Value::Null) }
           else { record["patch"] == crate::chipdb::sha256_hex(patch) }
        && record["sha256"] == crate::chipdb::sha256_file(&graph).ok()?)
        .then_some(graph)
}

impl Tools {
    pub fn find(tc: &NativeToolchain, die: &str) -> Result<Self, String> {
        // Prefer the local stack for an unconfigured machine. Explicit
        // suite and reference requests still select the original path.
        let force = std::env::var("FPGAFLOW_GOWIN_NATIVE").as_deref() == Ok("1");
        let explicit = std::env::var_os("FPGAFLOW_GOWIN").is_some_and(|s| !s.is_empty())
            || crate::packs::resolve_pack_dir(crate::packs::ToolPack::Gowin).is_some()
            || std::env::var("FPGAFLOW_GOWIN_PACKER").as_deref() == Ok("reference");
        if force || !explicit {
            let local = Self::native(tc, die);
            if force || local.is_ok() {
                return local;
            }
        }
        let root = root(tc);
        if crate::packs::trusted_env_dir_path(&root).is_none() {
            return Err("Missing Gowin toolchain. Install or link the gowin pack (`fpgaflow pack link gowin <dir>`) or set FPGAFLOW_GOWIN.".to_string());
        }
        let bin = root.join("bin");
        let exe = |name: &str| bin.join(format!("{name}{}", std::env::consts::EXE_SUFFIX));
        let pnr = exe("nextpnr-himbaechel");
        let pack = exe("gowin_pack");
        let gw1n2 = die == "GW1N-2";
        let chip = if gw1n2 {
            local_graph(&tc.root, die).ok_or_else(|| {
                "GW1N-1P5C requires the updated routing graph that excludes unreliable constant connections. Move any existing gowin-1p5 directory aside and run scripts/build_gowin_databases.py --die GW1N-2.".to_owned()
            })?
        } else {
            root.join(format!("share/nextpnr/himbaechel/gowin/chipdb-{die}.bin"))
        };
        for path in [&pnr, &pack, &chip] {
            if !path.is_file() {
                return Err(format!(
                    "Missing {}. Install or link the gowin pack (`fpgaflow pack link gowin <dir>`) or set FPGAFLOW_GOWIN.",
                    path.display()
                ));
            }
        }
        Ok(Self { root, pnr, pack, chip, gw1n2, native: false })
    }

    fn native(tc: &NativeToolchain, die: &str) -> Result<Self, String> {
        let root = tc.root.clone();
        let pnr = exact_grade_router(&root)
            .ok_or_else(|| "Run scripts/build_gowin_router.py to install the native router.".to_string())?;
        let chip = local_graph(&root, die).ok_or_else(|| format!(
            "Missing or mismatched native graph. Run scripts/build_gowin_databases.py --die {die}."))?;
        let pack = root.join("gowin-pack/apycula/gowin_pack.py");
        let tools = Self { root, pnr, pack, chip, gw1n2: die == "GW1N-2", native: true };
        // Check the accelerated installation even for doctor. Never fall
        // through to an unverified launcher if a native build was requested.
        tools.packer(tc, die)?;
        Ok(tools)
    }

    // Stock nextpnr interprets a standalone A suffix as engineering-sample
    // timing. Never hand it one of these part names, even as a fallback.
    pub(super) fn router(&self, tc: &NativeToolchain, speed: &str, area: bool, untimed: bool) -> Result<PathBuf, String> {
        if untimed {
            return installed_router(&tc.root, area, true).ok_or_else(|| {
                let option = if area { " --area" } else { "" };
                format!("Building this grade without timing requires the updated LogicRook router. Run python scripts/build_gowin_router.py{option} in a fresh toolchain or move the previous router aside.")
            });
        }
        if area {
            return installed_router(&tc.root, true, false).ok_or_else(|| {
                "Gowin Minimum area and Fast build require python scripts/build_gowin_router.py --area".to_owned()
            });
        }
        if !self.gw1n2 && !speed.starts_with('A') {
            return Ok(self.pnr.clone());
        }
        exact_grade_router(&tc.root).ok_or_else(|| format!(
            "Gowin grade {speed} requires the LogicRook router. Run python scripts/build_gowin_router.py."
        ))
    }

    pub(super) fn product_router(
        tc: &NativeToolchain,
        area: bool,
        die: &str,
        untimed: bool,
    ) -> Option<(PathBuf, PathBuf)> {
        // Stock graphs lack the additional characterized product arcs.
        if matches!(die, "GW1N-1" | "GW1NZ-1" | "GW5AT-60B" | "GW5AST-138C") {
            return None;
        }
        let graph = local_graph(&tc.root, die)?;
        let router = installed_router(&tc.root, area, untimed)?;
        Some((graph, router))
    }

    pub(super) fn output_mode(router: &Path, gw5: bool) -> Option<dsp::OutputMode> {
        use dsp::OutputMode;
        let data = fs::read(router.parent()?.join("build.json")).ok()?;
        let manifest = serde_json::from_slice::<Value>(&data).ok()?;
        let has = |name: &str, patch: &[u8]| manifest["patches"][name] == crate::chipdb::sha256_hex(patch);
        if gw5 {
            return has("0014-untimed-gw5a-oreg.patch",
                include_bytes!("../../../patches/nextpnr-gowin/0014-untimed-gw5a-oreg.patch"))
                .then_some(OutputMode::Gw5);
        }
        if !has("0009-output-register.patch",
            include_bytes!("../../../patches/nextpnr-gowin/0009-output-register.patch")) {
            return None;
        }
        if has("0015-small-output-registers.patch",
            include_bytes!("../../../patches/nextpnr-gowin/0015-small-output-registers.patch")) {
            Some(OutputMode::Mult9And18)
        } else {
            Some(OutputMode::Mult18)
        }
    }

    pub(super) fn set_product_graph(&mut self, graph: PathBuf) {
        self.chip = graph;
    }

    pub(super) fn configure_router(&self, cmd: &mut Command, selected: &Path) {
        if self.native || selected != self.pnr {
            cmd.arg("--chipdb").arg(&self.chip);
        } else {
            self.configure(cmd);
        }
    }

    fn stock_packer(&self, tc: &NativeToolchain) -> Command {
        // On Windows the suite's console launcher can report success without
        // starting Python when its own installation path contains a space.
        #[cfg(windows)]
        if let Some((python, script)) = stock_script(&self.root) {
            let mut cmd = tc.standalone_cmd(&python);
            cmd.arg(script);
            return cmd;
        }
        tc.standalone_cmd(&self.pack)
    }

    /// Run the same Apicula module, with native MessagePack and CRC support.
    /// Prefer the suite's launcher if the local installation is incomplete.
    pub(super) fn packer(
        &self,
        tc: &NativeToolchain,
        die: &str,
    ) -> Result<(Command, bool), String> {
        let mode = std::env::var("FPGAFLOW_GOWIN_PACKER").unwrap_or_else(|_| "auto".into());
        let fallback = || {
            let mut cmd = self.stock_packer(tc);
            self.configure(&mut cmd);
            (cmd, false)
        };
        if self.native && mode == "reference" {
            return Err("Native Gowin builds require the local packer. Unset FPGAFLOW_GOWIN_NATIVE to use the reference suite.".into());
        }
        if self.gw1n2 && mode == "reference" {
            return Err("The stock Apicula launcher does not register GW1N-2. Use the LogicRook packer.".into());
        }
        match mode.as_str() {
            "reference" => return Ok(fallback()),
            "auto" | "optimized" => {}
            _ => return Err("FPGAFLOW_GOWIN_PACKER must be auto, reference or optimized".into()),
        }
        let folder = tc.root.join("gowin-pack");
        let optimized = || -> Option<Command> {
            let record: Value =
                serde_json::from_slice(&fs::read(folder.join("build.json")).ok()?).ok()?;
            if record["sources"]
                != "0cce81d02beb711b0bcf755bb1c18f852275275740007e2c3f913031ee78cf86"
            {
                return None;
            }
            let python = Path::new(record["python"].as_str()?);
            if !python.is_absolute() || !python.is_file() {
                return None;
            }
            let db = format!("{die}.msgpack.xz");
            let files = record["files"].as_object()?;
            if !files.contains_key(&db) || !files.contains_key("gowin_pack.py") {
                return None;
            }
            for (name, expected) in files {
                if (name.ends_with(".py") || name.ends_with(".pyc") || *name == db)
                    && crate::chipdb::sha256_file(&folder.join("apycula").join(name)).ok()?
                        != expected.as_str()?
                {
                    return None;
                }
            }
            let mut c = tc.standalone_cmd(python);
            let entry = if self.gw1n2 {
                concat!(
                    include_str!("gowin/preload.py"),
                    "\n",
                    include_str!("gowin/gw1n2_pack.py"),
                    "\nsys.exit(run_packer(pack_gw1n2))",
                )
            } else {
                concat!(include_str!("gowin/preload.py"), "\nsys.exit(run_packer())")
            };
            c.args(["-I", "-B", "-S", "-c", entry])
                .arg(&folder).env("OPENBLAS_NUM_THREADS","1");
            Some(c)
        };
        match optimized(){
            Some(cmd)=>Ok((cmd,true)),
            None if mode=="auto" && !self.gw1n2 && !self.native=>Ok(fallback()),
            None=>Err("Missing or invalid accelerated Apicula installation. Run scripts/build_gowin_packer.py.".into())
        }
    }

    pub fn configure(&self, cmd: &mut Command) {
        let paths = [self.root.join("bin"), self.root.join("lib")];
        let current = std::env::var_os("PATH").unwrap_or_default();
        if let Ok(path) =
            std::env::join_paths(paths.into_iter().chain(std::env::split_paths(&current)))
        {
            cmd.env("PATH", path);
        }
        cmd.env("PYTHONDONTWRITEBYTECODE", "1")
            .env("YOSYSHQ_ROOT", &self.root);
    }
}

#[cfg(any(windows, test))]
fn stock_script(root: &Path) -> Option<(PathBuf, PathBuf)> {
    if !root.as_os_str().to_string_lossy().contains(' ') {
        return None;
    }
    let python = root.join("lib/python3.exe");
    let script = root.join("bin/gowin_pack-script.py");
    (python.is_file() && script.is_file()).then_some((python, script))
}

// The Windows OSS CAD Suite 2026-12-13 uses a Python console launcher.
// Only preload its audited entry point and small devices on roomy hosts.
// Unknown suites, explicit reference runs and custom launchers keep the
// original deferred command. The native packer has its own preload path.
#[cfg(any(windows, test))]
fn can_preload_stock(die: &str, cpus: usize, free: Option<u64>) -> bool {
    matches!(die, "GW1NZ-1" | "GW1N-1" | "GW1N-4" | "GW1N-9" | "GW1N-9C")
        && cpus >= 4 && free.is_some_and(|n| n >= 2 * 1024 * 1024 * 1024)
}

#[cfg(windows)]
fn stock_loader(tools: &Tools, tc: &NativeToolchain, die: &str) -> Option<Command> {
    use crate::chipdb::sha256_file;
    if std::env::var_os("FPGAFLOW_GOWIN_PACKER").is_some_and(|mode| mode != "auto")
        || !can_preload_stock(die, std::thread::available_parallelism().ok()?.get(), routing::available_memory())
    {
        return None;
    }
    let python = tools.root.join("lib/python3.exe");
    let entry = tools.root.join("bin/gowin_pack-script.py");
    let module = tools.root.join("lib/python3.11/site-packages/apycula/gowin_pack.py");
    if !python.is_file()
        || sha256_file(&tools.pack).ok()? != "6eccec0f9ef3e9e493b9b0ce7d60369a1ecf3fe0f20ec9ccce0b03f334a61811"
        || sha256_file(&entry).ok()? != "9843199baeb0c719ed0b401f03b1d0126cba99871f4169cd0760341037644fb7"
        || sha256_file(&module).ok()? != "7390e76a1bcaef02ef084b5870615d5743ea87979117d3090529eed9dabc136a"
    {
        return None;
    }
    let mut cmd = tc.standalone_cmd(&python);
    tools.configure(&mut cmd);
    cmd.args(["-I", "-B", "-c", include_str!("gowin/stock_preload.py")]);
    Some(cmd)
}

/// Isolate the device load in a single-use child. The parent is the only
/// writer to the start pipe. A failed or cancelled build drops the job.
pub(super) struct Packer {
    job: PackJob,
    pub(super) accelerated: bool,
}

enum PackJob {
    Deferred(Command),
    Loading(LoadingPacker),
}

struct LoadingPacker(Option<Child>);

impl Drop for LoadingPacker {
    fn drop(&mut self) {
        if let Some(mut child) = self.0.take() {
            // The isolated loader has no subprocesses and has not been
            // allowed to pack a netlist yet.
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

impl Packer {
    pub(super) fn prepare(
        tools: &Tools,
        tc: &NativeToolchain,
        die: &str,
        dir: &Path,
        route: &Path,
        image: &Path,
    ) -> Result<Self, Stop> {
        let (mut cmd, accelerated) = tools.packer(tc, die).map_err(Stop::Refused)?;
        #[cfg(windows)]
        let loading = if accelerated {
            true
        } else if let Some(loader) = stock_loader(tools, tc, die) {
            cmd = loader;
            true
        } else {
            false
        };
        #[cfg(not(windows))]
        let loading = accelerated;
        cmd.current_dir(dir)
            .arg("-d").arg(die)
            .arg("-o").arg(image)
            .arg(route);
        let job = if loading {
            let child = cmd.stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped())
                .spawn()
                .map_err(|e| Stop::Refused(format!("Could not start the Gowin packer: {e}")))?;
            PackJob::Loading(LoadingPacker(Some(child)))
        } else {
            PackJob::Deferred(cmd)
        };
        Ok(Self { job, accelerated })
    }

    pub(super) fn run(self, worker: &Ctx<'_, impl Fn()>) -> Result<ProcOutcome, Stop> {
        use std::io::Write;
        let timeout = Some(Duration::from_secs(600));
        let mut child = match self.job {
            PackJob::Deferred(cmd) => return worker.run(cmd, timeout),
            PackJob::Loading(mut job) => {
                if worker.cancelled() {
                    return Err(Stop::Cancelled);
                }
                job.0.take().expect("pending packer")
            }
        };
        // A broken pipe indicates an early loader failure. Collect stderr
        // below so its traceback reaches pack.log.
        if let Some(mut input) = child.stdin.take() {
            let _ = input.write_all(b"1");
        }
        let result = collect_child(
            child, ToolIo::Log, &|| worker.cancelled(), timeout, &mut |_| {},
        );
        if result.end == ProcEnd::Cancelled {
            return Err(Stop::Cancelled);
        }
        Ok(result)
    }
}

#[derive(Clone, Copy)]
pub struct Part {
    pub model: &'static str,
    pub package: &'static str,
    pub speed: &'static str,
    pub code: &'static str,
    build: &'static str,
}

impl Part {
    pub fn supported(&self) -> bool {
        matches!(self.build, "yes" | "untimed")
    }

    pub fn untimed(&self) -> bool {
        self.build == "untimed"
    }

    pub fn preference(&self) -> (bool, bool, bool) {
        (self.untimed(), !self.speed.starts_with('C'), self.speed == "ES")
    }
}

pub fn untimed(model: &str, code: &str) -> bool {
    parts().any(|p| p.model == model && p.code == code && p.untimed())
}

pub fn parts() -> impl Iterator<Item = Part> {
    include_str!("../../../lib/gowin_parts.tsv")
        .lines()
        .filter_map(|line| {
            let mut cols = line.split('\t');
            let model = cols.next()?;
            if !model.starts_with("GW") {
                return None;
            }
            Some(Part {
                model,
                package: cols.next()?,
                speed: cols.next()?,
                code: cols.next()?,
                build: cols.next()?,
            })
        })
}

/// The router selects the graph by stripping the grade from the order code.
/// Older labels sometimes designate a differently named graph on the same die.
/// Package and speed validation still uses the exact requested part.
pub(super) fn legacy_graph(model: &str, part: &str) -> Option<&'static str> {
    include_str!("../../../lib/gowin_legacy.tsv")
        .lines()
        .find_map(|line| {
            let mut fields = line.split('\t');
            (fields.next()? == model && fields.nth(2)? == part).then(|| fields.next()).flatten()
        })
}

/// Only WLCSP49 uses different ball labels. Never pass the user's WLCSP
/// numbers directly to the MBGA graph, even if a label happens to exist.
pub(super) fn router_constraints(
    model: &str,
    package: &str,
    c: &ParsedConstraints,
    user_file: &Path,
) -> Result<PathBuf, String> {
    if (model, package) != ("GW1NS-4", "WLCSP49") {
        return Ok(user_file.to_path_buf());
    }
    let package_pads = pins(model, package);
    let graph = pins("GW1NSR-4C", "MBGA64P");
    let mut routed = c.clone();
    for label in routed.pins.values_mut() {
        let physical = package_pads.iter().find(|p| p.name == label)
            .ok_or_else(|| format!("Unknown {package} ball {label}"))?;
        let mut matching = graph.iter().filter(|p| p.site == physical.site && p.bank == physical.bank);
        let graph_pad = matching.next().ok_or_else(|| format!("Missing graph pad for ball {label}"))?;
        if matching.next().is_some() || graph_pad.reserved() || physical.reserved() {
            return Err(format!("Ambiguous or reserved pad for {package} ball {label}"));
        }
        *label = graph_pad.name.into();
    }
    let path = user_file.with_file_name("router_pins.cst");
    fs::write(&path, write(&routed)).map_err(|e| e.to_string())?;
    Ok(path)
}

pub(super) fn device<'a>(
    rows: &'a [DeviceRow],
    name: &str,
) -> Result<Option<(&'a DeviceRow, String)>, String> {
    let (model, code) = name.split_once(':').unwrap_or(("", name));
    let candidates: Vec<_> = parts()
        .filter(|p| {
            p.code.eq_ignore_ascii_case(code)
                && (model.is_empty() || p.model.eq_ignore_ascii_case(model))
        })
        .collect();
    if candidates.len() > 1 {
        let choices = candidates
            .iter()
            .map(|p| format!("{}:{}", p.model, p.code))
            .collect::<Vec<_>>();
        return Err(format!(
            "Ambiguous Gowin revision. Select one of {}",
            choices.join(", ")
        ));
    }
    Ok(candidates.first().and_then(|p| {
        rows.iter()
            .find(|r| r.flow == "gowin" && r.device == p.model)
            .map(|d| (d, p.code.to_owned()))
    }))
}

pub(super) fn resolve(
    dev: &DeviceRow,
    code: &str,
    package: Option<String>,
    speed: &str,
) -> Result<PartChoice, String> {
    let mut options: Vec<_> = parts()
        .filter(|p| {
            p.model == dev.device
                && (code.is_empty() || p.code.eq_ignore_ascii_case(code))
                && package
                    .as_ref()
                    .is_none_or(|v| v.eq_ignore_ascii_case(p.package))
                && (speed.is_empty() || p.speed.eq_ignore_ascii_case(speed))
        })
        .collect();
    // Prefer a characterized grade whenever the user leaves the exact part open.
    if !options.is_empty() && !options.iter().any(Part::supported) {
        return Err("Pin lookup only. The matched Gowin router has no verified timing table for this grade.".into());
    }
    options.retain(Part::supported);
    options.sort_by_key(Part::preference);
    let p = options.first().ok_or_else(|| {
        format!(
            "No matching order code for {}. Check package and speed grade.",
            dev.device
        )
    })?;
    Ok(PartChoice {part:p.code.into(),package:p.package.into(),speed:p.speed.into(),
        message:(options.len()>1).then(||format!("Selected {} for {}. Supply a full order code to select an exact voltage and grade.",p.code,dev.device))})
}

pub struct Pin {
    pub name: &'static str,
    pub bank: &'static str,
    pub site: &'static str,
    pub functions: &'static str,
}

impl Pin {
    pub fn reserved(&self) -> bool {
        self.name.contains('_')
            || self.functions.split(',').any(|s| {
                matches!(
                    s,
                    "TMS"
                        | "TDI"
                        | "TCK"
                        | "TDO"
                        | "JTAGSEL_N"
                        | "RECONFIG_N"
                        | "DONE"
                        | "READY"
                        | "CFGBVS"
                        | "VCCEN"
                )
            })
    }
    fn clock(&self) -> bool {
        self.functions
            .split(',')
            .any(|s| s.contains("GCLKT") || s.contains("GCLKC"))
    }
}

pub fn pins(model: &str, package: &str) -> Vec<Pin> {
    include_str!("../../../lib/gowin_io.tsv")
        .lines()
        .filter_map(|line| {
            let mut cols = line.split('\t');
            if !cols.next()?.eq_ignore_ascii_case(model)
                || !cols.next()?.eq_ignore_ascii_case(package)
            {
                return None;
            }
            Some(Pin {
                name: cols.next()?,
                bank: cols.next()?,
                site: cols.next()?,
                functions: cols.next()?,
            })
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn preload_stock_requires_capacity_and_a_small_device() {
        let ample = Some(3u64 << 30);
        assert!(can_preload_stock("GW1NZ-1", 4, ample));
        assert!(!can_preload_stock("GW1NZ-1", 2, ample));
        assert!(!can_preload_stock("GW1NZ-1", 4, None));
        assert!(!can_preload_stock("GW1NZ-1", 4, Some(1 << 30)));
        assert!(!can_preload_stock("GW5A-25A", 16, ample));
    }

    #[test]
    fn stock_packer_uses_the_suites_own_python_for_paths_with_spaces() {
        let dir = new_run_dir("gowin_launcher").unwrap();
        let root = dir.join("OSS CAD Suite");
        let python = root.join("lib/python3.exe");
        let script = root.join("bin/gowin_pack-script.py");
        fs::create_dir_all(python.parent().unwrap()).unwrap();
        fs::create_dir_all(script.parent().unwrap()).unwrap();
        fs::write(&script, b"").unwrap();
        assert!(stock_script(&root).is_none());
        fs::write(&python, b"").unwrap();
        assert_eq!(stock_script(&root), Some((python, script)));
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn package_and_revision_are_part_of_a_gowin_target() {
        let all = crate::core::read_devices_checked(
            Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap(),
        )
        .unwrap();
        let code = "GW1NR-LV9QN88PC6/I5";
        assert!(resolve_device(&all, code)
            .unwrap_err()
            .contains("Ambiguous"));
        for p in parts().filter(Part::supported) {
            let target = format!("{}:{}", p.model, p.code);
            let (d, suffix) = resolve_device(&all, &target).unwrap();
            let selected = resolve(d, &suffix, None, "").unwrap();
            assert_eq!(selected.package, p.package);
            assert_eq!(selected.speed, p.speed);
            assert_eq!(selected.part, p.code);
            assert!(!pins(p.model, p.package).is_empty());
            assert!(resolve(d, &suffix, Some("BAD".into()), "").is_err());
        }
    }

    #[test]
    fn root_discovery_precedence_env_over_pack_over_bundled_over_path() {
        let base = new_run_dir("gowin_prec").unwrap();
        let write_exe = |p: PathBuf| {
            fs::write(&p, b"").unwrap();
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
            }
        };
        let make = |name: &str| {
            let d = base.join(name);
            fs::create_dir_all(d.join("bin")).unwrap();
            fs::create_dir_all(d.join("share/nextpnr/himbaechel/gowin")).unwrap();
            write_exe(d.join(format!("bin/nextpnr-himbaechel{}", std::env::consts::EXE_SUFFIX)));
            write_exe(d.join(format!("bin/gowin_pack{}", std::env::consts::EXE_SUFFIX)));
            fs::write(d.join("share/nextpnr/himbaechel/gowin/chipdb-GW1N-9C.bin"), b"").unwrap();
            d
        };
        let env_d = make("env");
        let pack_d = make("pack");
        let path_d = make("path");
        let tc = base.join("tc");
        fs::create_dir_all(&tc).unwrap();
        let path_dirs = vec![path_d.join("bin")];

        assert_eq!(root_with(None, None, &tc, None, &path_dirs), path_d);
        let bundled = make("tc/oss-cad-suite");
        assert_eq!(root_with(None, None, &tc, None, &path_dirs), bundled);
        assert_eq!(root_with(None, Some(pack_d.clone()), &tc, None, &path_dirs), pack_d);
        assert_eq!(
            root_with(Some(env_d.as_os_str().to_os_string()), Some(pack_d.clone()), &tc, None, &path_dirs),
            env_d
        );
        // Relative or '..' env overrides are rejected cleanly.
        assert_eq!(
            root_with(Some(std::ffi::OsString::from(".")), Some(pack_d.clone()), &tc, None, &path_dirs),
            PathBuf::new()
        );
        assert_eq!(
            root_with(Some(env_d.join("..").join("env").into_os_string()), Some(pack_d), &tc, None, &path_dirs),
            PathBuf::new()
        );
        let _ = fs::remove_dir_all(&base);
    }
}
