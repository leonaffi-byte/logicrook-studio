// SPDX-License-Identifier: MPL-2.0
//! Compare ECP5 packed mappings and Artix-7 physical placements.
//! Independent Artix mappings and seeds share the placement worker limit.
use super::*;
use crate::core::{MappingResult, Objective, Optimization};
use artix7::remap::Pairing;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Mapping {
    Standard,
    Five,
    Narrow,
    Four,
    Uniform,
    RegisterAware,
    PreferFive,
}

impl Mapping {
    fn for_objective(objective: Objective) -> &'static [Self] {
        use Mapping::*;
        match objective {
            Objective::Performance | Objective::FastBuild => &[],
            Objective::Balanced => &[Standard, Five],
            Objective::Automatic => &[Standard, Five, Narrow],
            Objective::MinimumArea => &[Standard, Five, Narrow, Four],
        }
    }

    fn artix_mappings(mode: Objective) -> &'static [Self] {
        use Mapping::*;
        match mode {
            Objective::Performance | Objective::FastBuild => &[],
            Objective::Balanced => &[Standard, Uniform],
            Objective::Automatic => &[Standard, Uniform, RegisterAware],
            Objective::MinimumArea => &[Standard, Uniform, RegisterAware, PreferFive],
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::Standard => "Standard",
            Self::Five => "5-input LUTs",
            Self::Narrow => "No wide LUTs",
            Self::Four => "4-input LUTs",
            Self::Uniform => "Uniform LUT cost",
            Self::RegisterAware => "Register-aware",
            Self::PreferFive => "Prefer 5-input LUTs",
        }
    }

    fn script(
        self,
        read: &str,
        hierarchy: &str,
        top_flag: &str,
        dest: &str,
        library: artix7::library::Mode,
    ) -> String {
        let synth = format!("synth_ecp5 {top_flag}");
        let pass = match self {
            Self::Standard => unreachable!("standard mapping uses the normal synthesis path"),
            Self::Narrow => format!("{synth}-nowidelut"),
            Self::Uniform | Self::PreferFive | Self::RegisterAware => {
                let (options, cost) = match self {
                    Self::Uniform => ("", Some("6:1")),
                    Self::PreferFive => ("", Some("5:1,2")),
                    _ => ("-nowidelut -dff", None),
                };
                let pass = artix7::map_luts(read, hierarchy, top_flag, options, cost, library);
                let write = WRITE_SYNTH_NETLIST.replace("synth.json", dest);
                return format!("{pass}; {write}");
            }
            Self::Five | Self::Four => {
                let args = if self == Self::Five {
                    "-maxlut 5"
                } else {
                    "-lut 4"
                };
                // Keep the ECP5 arithmetic, memory, FF and cell mapping passes.
                // The standard pass checks for latches before these trials are accepted.
                format!("{synth}-run :map_luts; abc9 -W 300 {args}; clean; {synth}-run map_cells:")
            }
        };
        let write = WRITE_SYNTH_NETLIST.replace("synth.json", dest);
        format!("{read}; {hierarchy}; {pass}; {write}")
    }
}

struct Trial {
    kind: Mapping,
    synthesized: bool,
    ready_for_placement: bool,
    dir: PathBuf,
    netlist: PathBuf,
    paired_input: Option<PathBuf>,
    resources: routing::Resources,
    result: MappingResult,
}

impl Trial {
    // The paired placement uses its own netlist. Keep the synthesis
    // reference intact for promotion, simulation and formal comparison.
    fn input(&self) -> &Path {
        self.paired_input.as_deref().unwrap_or(&self.netlist)
    }

    // Preserve the original placement and the independent synthesis
    // reference while measuring optional dual-output candidates.
    fn paired(
        &self,
        root: &Path,
        top: &str,
        pairing: Pairing,
    ) -> Result<Option<(Self, usize)>, String> {
        let (folder, label) = match pairing {
            Pairing::Dual => ("paired", "dual LUTs"),
            Pairing::Xor => ("xor", "shared XOR + dual LUTs"),
            Pairing::Enables => ("enables", "shared enables + dual LUTs"),
        };
        let dir = root.join(folder);
        fs::create_dir(&dir).map_err(|e| e.to_string())?;
        let mapped = self.dir.join("route_input.json");
        let source = if pairing != Pairing::Xor && mapped.is_file() {
            &mapped
        } else {
            &self.netlist
        };
        let input = dir.join("route_input.json");
        let count = artix7::remap::pair_luts(source, top, &input, pairing)?;
        if count == 0 {
            return Ok(None);
        }
        fs::copy(self.dir.join("pins.xdc"), dir.join("pins.xdc")).map_err(|e| e.to_string())?;
        Ok(Some((
            Self {
                kind: self.kind,
                synthesized: true,
                ready_for_placement: true,
                dir,
                netlist: self.netlist.clone(),
                paired_input: Some(input),
                resources: self.resources,
                result: MappingResult {
                    mapping: format!("{} + {label}", self.kind.label()),
                    cells: None,
                    mhz: None,
                    status: "Pending".into(),
                },
            },
            count,
        )))
    }
}

type Batch = std::collections::BTreeMap<PathBuf, Vec<SeedOut>>;

pub(super) struct Search {
    artix: bool,
    root: PathBuf,
    trials: Vec<Trial>,
}

impl Drop for Search {
    fn drop(&mut self) {
        // This private directory was created exclusively for this build.
        let _ = fs::remove_dir_all(&self.root);
    }
}

pub(super) fn synthesis_command(tc: &NativeToolchain, exe: &Path, dir: &Path) -> Command {
    let mut cmd = tc.cmd(exe);
    cmd.current_dir(dir);
    #[cfg(windows)]
    {
        // Concurrent Windows ABC jobs can generate identical scratch names.
        let private = synthesis_temp_alias(dir).or_else(|| {
            (!dir.to_string_lossy().contains(char::is_whitespace)).then(|| dir.to_path_buf())
        });
        if let Some(temp) = private.or_else(|| synthesis_temp_alias(&std::env::temp_dir())) {
            cmd.env("TEMP", &temp).env("TMP", &temp);
        }
    }
    cmd
}

pub(super) fn ecp5_options(
    c: &mut Command,
    dev: &DeviceRow,
    pkg: &str,
    speed: &str,
    pins: &Path,
    unconstrained: bool,
) {
    c.arg(format!("--{}", dev.nextpnr_name()))
        .args(["--package", pkg, "--speed", speed, "--lpf"])
        .arg(pins)
        .args([
            "--placer",
            "heap",
            "--router",
            "router1",
            "--ff-ofx",
            "--wide-lut-selects",
        ]);
    if unconstrained {
        c.arg("--lpf-allow-unconstrained");
    }
}

impl Search {
    pub(super) fn new(mode: Objective, out: &Path, artix: bool) -> Result<Option<Self>, Stop> {
        let mappings = if artix {
            Mapping::artix_mappings(mode)
        } else {
            Mapping::for_objective(mode)
        };
        if mappings.is_empty() {
            return Ok(None);
        }
        let root = out.join("mapping_trials");
        fs::create_dir(&root).map_err(io_error)?;
        let mut search = Self {
            artix,
            root,
            trials: Vec::new(),
        };
        for (i, &kind) in mappings.iter().enumerate() {
            let dir = search.root.join(i.to_string());
            fs::create_dir(&dir).map_err(io_error)?;
            let netlist = if i == 0 { out } else { &dir }.join("synth.json");
            search.trials.push(Trial {
                kind,
                synthesized: kind == Mapping::Standard,
                ready_for_placement: false,
                dir,
                netlist,
                paired_input: None,
                resources: routing::Resources::Logic,
                result: MappingResult {
                    mapping: kind.label().into(),
                    cells: None,
                    mhz: None,
                    status: "Pending".into(),
                },
            });
        }
        Ok(Some(search))
    }

    pub(super) fn synthesize<R: Fn()>(
        &mut self,
        tc: &NativeToolchain,
        exe: &Path,
        dir: &Path,
        ctx: &Ctx<'_, R>,
        standard: Command,
        read: &str,
        hierarchy: &str,
        flag: &str,
        library: artix7::library::Mode,
    ) -> Result<ProcOutcome, Stop> {
        ctx.log(format!(
            "Comparing {} {} synthesis mappings.",
            self.trials.len(),
            if self.artix { "Artix-7" } else { "ECP5" }
        ));
        let cancel = ctx.cancel;
        let res = std::thread::scope(|scope| {
            for (i, trial) in self.trials.iter_mut().enumerate().skip(1) {
                let script = trial.kind.script(
                    read,
                    hierarchy,
                    flag,
                    &format!("mapping_trials/{i}/synth.json"),
                    library,
                );
                trial.result.status = "Synthesis failed".into();
                // Each ABC process needs a distinct scratch directory. The
                // relative Verilog paths remain rooted at the original job.
                let mut cmd = synthesis_command(tc, exe, &trial.dir);
                cmd.current_dir(dir).args(["-q", "-p", &script]);
                // A worker that cannot start simply leaves this optional trial unavailable.
                let _ = std::thread::Builder::new().spawn_scoped(scope, move || {
                    if cancel.load(Ordering::Relaxed) {
                        return;
                    }
                    let run = run_quiet(cmd, Some(cancel), None);
                    if run.success() && trial.netlist.is_file() {
                        trial.synthesized = true;
                    }
                    let _ = fs::write(trial.dir.join("synth.log"), run.output);
                });
            }
            ctx.run(standard, None)
        })?;
        if ctx.cancelled() {
            return Err(Stop::Cancelled);
        }
        Ok(res)
    }

    pub(super) fn screen<R: Fn()>(
        &mut self,
        ctx: &Ctx<'_, R>,
        tc: &NativeToolchain,
        pnr: &Path,
        dev: &DeviceRow,
        pkg: &str,
        speed: &str,
        pins: &Path,
        allow_unc: bool,
        top: &str,
        ports: &CheckPorts,
        resources: routing::Resources,
    ) -> Result<(), Stop> {
        for trial in &mut self.trials {
            if ctx.cancelled() {
                return Err(Stop::Cancelled);
            }
            let name = trial.kind.label();
            if trial.kind == Mapping::Standard {
                trial.resources = resources;
            } else {
                if !trial.synthesized {
                    ctx.log(format!("{name} unavailable. Synthesis failed."));
                    continue;
                }
                let Ok(mut model) = read_netlist(&trial.netlist) else {
                    trial.result.status = "Invalid netlist".into();
                    continue;
                };
                let interface = synth_interface(Some(&model), top, &dev.flow, dev.nextpnr_name());
                if interface.top != top || &interface.check_ports != ports {
                    trial.result.status = "Port mismatch".into();
                    continue;
                }
                trial.resources = interface.resources;
                if self.artix {
                    artix7::initialize(&mut model, top, &trial.netlist)?;
                } else {
                    define_startup(&mut model, top, &trial.netlist, ctx)?;
                }
            }
            if self.artix {
                // Pack-only counts logical LUT outputs. Comparing physical
                // occupancy requires complete placements for every mapping.
                fs::copy(pins, trial.dir.join("pins.xdc")).map_err(io_error)?;
                trial.ready_for_placement = true;
                continue;
            }
            let mut cmd = tc.standalone_cmd(pnr);
            cmd.current_dir(&trial.dir)
                .arg("--json")
                .arg(&trial.netlist)
                .arg("--pack-only");
            ecp5_options(&mut cmd, dev, pkg, speed, pins, allow_unc);
            let run = ctx.run(cmd, None)?;
            if run.success() {
                trial.result.cells = crate::core::parse_utilization_text(&run.output)
                    .iter()
                    .find(|u| u.name == "TRELLIS_COMB")
                    .map(|u| u.used);
            }
            trial.result.status = "Skipped".into();
            match trial.result.cells {
                Some(cells) => ctx.log(format!("{name} packs into {cells} logic cells.")),
                None if trial.kind == Mapping::Standard => ctx.log(
                    "No standard packing estimate. Keeping the standard mapping as a fallback.",
                ),
                None => trial.result.status = "Packing unavailable".into(),
            }
        }
        // Stable order makes ties deterministic, preferring the standard mapping.
        self.trials
            .sort_by_key(|t| t.result.cells.unwrap_or(u64::MAX));
        Ok(())
    }

    // Share a bounded queue across mappings and seeds in each round.
    // Only newly added trials may run. Earlier placements remain intact.
    pub(super) fn batch<R: Fn()>(
        &self,
        ctx: &Ctx<'_, R>,
        seeds: u32,
        first: usize,
        mut prepare: impl FnMut(&Path, &Path) -> PathBuf,
        route: impl Fn(u32, usize, &str, &Path, &Path, routing::Resources, &Mutex<Vec<SeedOut>>) + Sync,
    ) -> Result<Batch, Stop> {
        let mut by_dir = Batch::new();
        if !self.artix || seeds == 0 {
            return Ok(by_dir);
        }
        let candidates: Vec<_> = self.trials[first..]
            .iter()
            .filter(|t| t.ready_for_placement)
            .collect();
        if candidates.len() < 2 {
            return Ok(by_dir);
        }
        let total = candidates.len() * seeds as usize;
        let jobs = candidates
            .iter()
            .map(|t| routing::jobs("artix7", total, t.input()))
            .min()
            .unwrap_or(1);
        if jobs <= seeds as usize {
            // One mapping already keeps all available workers busy.
            return Ok(by_dir);
        }
        let mut batch = Vec::new();
        for t in candidates {
            if ctx.cancelled() {
                return Err(Stop::Cancelled);
            }
            by_dir.insert(t.dir.clone(), Vec::new());
            batch.push((t, prepare(&t.dir, t.input())));
        }
        ctx.log(format!(
            "Routing {} mappings, {seeds} seeds each, {jobs} workers total.",
            batch.len()
        ));
        let _ = ctx.tx.send(BuildEvent::Progress(BuildProgress::Seeds {
            finished: 0,
            total,
        }));
        let cancel = ctx.cancel;
        let results = Mutex::new(Vec::new());
        let next = Mutex::new(0..total);
        let worker = || {
            while !cancel.load(Ordering::Relaxed) {
                let Some(i) = next.lock().unwrap_or_else(|e| e.into_inner()).next() else {
                    break;
                };
                let (t, input) = &batch[i % batch.len()];
                let seed = (i / batch.len()) as u32 + 1;
                route(
                    seed,
                    total,
                    &t.result.mapping,
                    &t.dir,
                    input,
                    t.resources,
                    &results,
                );
            }
        };
        std::thread::scope(|scope| {
            for _ in 1..jobs {
                if std::thread::Builder::new()
                    .spawn_scoped(scope, worker)
                    .is_err()
                {
                    break;
                }
            }
            worker();
        });
        if ctx.cancelled() {
            return Err(Stop::Cancelled);
        }
        for seed in results.into_inner().unwrap_or_else(|e| e.into_inner()) {
            let trial = seed
                .out
                .parent()
                .and_then(|path| by_dir.get_mut(path))
                .ok_or_else(|| Stop::Refused("Unknown mapping directory in route result".into()))?;
            trial.push(seed);
        }
        Ok(by_dir)
    }

    pub(super) fn choose<R: Fn()>(
        &mut self,
        ctx: &Ctx<'_, R>,
        mode: Objective,
        target: f64,
        out: &Path,
        pair_top: Option<&str>,
        mut batch: impl FnMut(&Self, usize) -> Result<Batch, Stop>,
        mut route: impl FnMut(&Path, &Path, routing::Resources) -> Vec<SeedOut>,
    ) -> Result<(Vec<SeedOut>, routing::Resources, Optimization), Stop> {
        let mut winner: Option<usize> = None;
        let mut winning_routes = Vec::new();
        let mut best_mhz = None;
        let mut best_area = None;
        let initial = self.trials.len();
        let mut completed = batch(self, 0)?;
        let alternatives = [Pairing::Dual, Pairing::Xor, Pairing::Enables];
        for i in 0..initial + alternatives.len() {
            if i == initial {
                let (Some(base), Some(top)) = (winner, pair_top) else {
                    break;
                };
                if !self.artix || mode != Objective::MinimumArea {
                    break;
                }
                // Paired trials all depend on the first round, never on
                // one another. Dense XOR needs the original standard graph.
                let standard = self
                    .trials
                    .iter()
                    .position(|t| t.kind == Mapping::Standard && t.ready_for_placement)
                    .unwrap_or(base);
                for kind in alternatives {
                    if ctx.cancelled() {
                        return Err(Stop::Cancelled);
                    }
                    let source = if kind == Pairing::Xor { standard } else { base };
                    match self.trials[source].paired(&self.root, top, kind) {
                        Ok(Some((trial, count))) => {
                            ctx.log(format!("Testing {count} dual-output LUT pairs."));
                            self.trials.push(trial);
                        }
                        Ok(None) => {}
                        Err(e) => {
                            ctx.log(format!("Skipping the extra dual-output placement ({e})."))
                        }
                    }
                }
                completed = batch(self, initial)?;
            }
            // Evaluate in a fixed order even when a later route finished first.
            let Some(trial) = self.trials.get_mut(i) else {
                break;
            };
            if self.artix && !trial.ready_for_placement {
                continue;
            }
            if !self.artix && trial.kind != Mapping::Standard && trial.result.cells.is_none() {
                continue;
            }
            if ctx.cancelled() {
                return Err(Stop::Cancelled);
            }
            ctx.log(format!("Evaluating {}…", trial.result.mapping));
            let mut routes = completed
                .remove(&trial.dir)
                .unwrap_or_else(|| route(&trial.dir, trial.input(), trial.resources));
            for r in &mut routes {
                if r.end == ProcEnd::Exited(0) && !r.json.is_file() {
                    r.end = ProcEnd::Exited(1);
                    r.mhz = None;
                }
            }
            if ctx.cancelled() {
                return Err(Stop::Cancelled);
            }
            let mut valid = routes
                .iter()
                .filter(|r| r.end == ProcEnd::Exited(0) && r.out.is_file() && r.json.is_file())
                .peekable();
            if valid.peek().is_none() {
                trial.result.status = "Routing failed".into();
                ctx.log(format!("{} could not be routed.", trial.result.mapping));
                if let Some(log) = routes.first().and_then(|r| fs::read_to_string(&r.log).ok()) {
                    for line in error_lines(&log, 2) {
                        ctx.log(line);
                    }
                }
                continue;
            }
            let fastest = valid
                .max_by(|a, b| reuse::rank((a.seed, a.mhz), (b.seed, b.mhz)))
                .unwrap();
            let mhz = fastest.mhz;
            if self.artix {
                let report = trial.dir.join(format!("s{}.report.json", fastest.seed));
                trial.result.cells = artix7::placed_sites(&fastest.json, &report);
                if let Some(sites) = trial.result.cells {
                    ctx.log(format!(
                        "{} uses {sites} physical LUT sites.",
                        trial.result.mapping
                    ));
                } else {
                    trial.result.status = "Placement count unavailable".into();
                    continue;
                }
            }
            trial.result.mhz = mhz;
            let met = mhz.is_some_and(|v| v >= target);
            trial.result.status = match mhz {
                None => "No clock",
                Some(_) if met => "Met target",
                Some(_) => "Missed target",
            }
            .into();
            // ECP5 tries candidates in packed-size order. Artix ranks the
            // completed physical placements in stable mapping order.
            let better = if self.artix {
                prefer_placement((mhz, trial.result.cells), (best_mhz, best_area), target)
            } else {
                mhz > best_mhz
            };
            if winner.is_none() || better {
                winner = Some(i);
                best_mhz = mhz;
                best_area = trial.result.cells;
                winning_routes = routes;
            }
            if met && !self.artix {
                break;
            }
        }
        let Some(index) = winner else {
            return Ok((Vec::new(), routing::Resources::Logic, self.report(mode, "")));
        };
        let chosen = &self.trials[index];
        if chosen.kind != Mapping::Standard {
            fs::rename(&chosen.netlist, out.join("synth.json")).map_err(io_error)?;
            fs::rename(
                chosen.netlist.with_file_name("synth.log"),
                out.join("synth.log"),
            )
            .map_err(io_error)?;
        }
        let mapped = chosen.dir.join("route_input.json");
        if self.artix && mapped.is_file() {
            fs::rename(mapped, out.join("route_input.json")).map_err(io_error)?;
        }
        for seed in &mut winning_routes {
            if self.artix {
                let name = format!("s{}.report.json", seed.seed);
                let report = chosen.dir.join(&name);
                if report.is_file() {
                    fs::rename(report, out.join(name)).map_err(io_error)?;
                }
            }
            for file in [&mut seed.out, &mut seed.json, &mut seed.log] {
                if file.is_file() {
                    let dest = out.join(file.file_name().unwrap());
                    fs::rename(&*file, &dest).map_err(io_error)?;
                    *file = dest;
                }
            }
        }
        let report = self.report(mode, &chosen.result.mapping);
        ctx.log(report.summary());
        Ok((winning_routes, chosen.resources, report))
    }

    fn report(&self, objective: Objective, selected: &str) -> Optimization {
        Optimization {
            physical_luts: self.artix,
            objective,
            selected: selected.into(),
            trials: self.trials.iter().map(|t| t.result.clone()).collect(),
        }
    }
}

// Prefer measured routes to unclocked routes. Among timing passes choose
// the smallest physical footprint. Otherwise keep the fastest near miss.
fn prefer_placement(
    (mhz, area): (Option<f64>, Option<u64>),
    (prev, size): (Option<f64>, Option<u64>),
    target: f64,
) -> bool {
    if mhz.is_some_and(|m| m >= target) && prev.is_some_and(|m| m >= target) {
        area < size || (area == size && mhz > prev)
    } else {
        mhz > prev || (mhz == prev && area < size)
    }
}

fn io_error(e: std::io::Error) -> Stop {
    Stop::Refused(format!("Cannot stage optimization files: {e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn physical_area_respects_timing_before_minimizing() {
        let prefer =
            |mhz, area, old, size| prefer_placement((mhz, Some(area)), (old, Some(size)), 100.0);
        assert!(prefer(Some(103.), 32, Some(150.), 40));
        assert!(!prefer(Some(99.), 25, Some(103.), 32));
        assert!(prefer(Some(100.), 67, Some(99.), 23));
        assert!(prefer(Some(94.), 40, Some(93.), 12));
        assert!(!prefer(None, 20, Some(90.), 40));
        assert!(prefer(None, 20, None, 30));
        assert!(prefer(Some(110.), 30, Some(109.), 30));
        assert!(!prefer(Some(110.), 30, Some(110.), 30));
    }

    #[test]
    fn artix_workers_keep_each_seed_in_its_mapping_directory() {
        let dir = create_run_dir(&std::env::temp_dir(), "artix_batch").unwrap();
        let mut search = Search::new(Objective::MinimumArea, &dir, true)
            .ok()
            .unwrap()
            .unwrap();
        let (tx, _rx) = mpsc::channel();
        let cancel = AtomicBool::new(false);
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &cancel,
        };
        for (i, t) in search.trials.iter_mut().enumerate() {
            t.ready_for_placement = i != 1;
            fs::write(&t.netlist, t.kind.label()).unwrap();
        }
        let batch = |seeds| {
            search.batch(
                &ctx,
                seeds,
                0,
                |_, input| input.to_owned(),
                |seed, total, name, folder, input, _, results| {
                    assert_eq!(fs::read_to_string(input).unwrap(), name);
                    assert_eq!(total, 3 * seeds as usize);
                    assert!((1..=seeds).contains(&seed));
                    results.lock().unwrap().push(SeedOut {
                        seed,
                        end: ProcEnd::Exited(0),
                        secs: 0.1,
                        mhz: Some(1.),
                        timer: None,
                        out: folder.join(format!("s{seed}.fasm")),
                        json: folder.join("post"),
                        log: folder.join("log"),
                    });
                },
            )
        };
        for seeds in [1, 2, 8] {
            let done = batch(seeds).ok().unwrap();
            let jobs = routing::jobs("artix7", 3 * seeds as usize, &search.trials[0].netlist);
            if seeds as usize >= jobs {
                assert!(done.is_empty());
                continue;
            }
            assert_eq!(done.len(), 3);
            assert!(!done.contains_key(&search.trials[1].dir));
            for results in done.values() {
                let mut ids: Vec<_> = results.iter().map(|r| r.seed).collect();
                ids.sort_unstable();
                assert_eq!(ids, (1..=seeds).collect::<Vec<_>>());
            }
        }
        cancel.store(true, Ordering::Relaxed);
        if std::thread::available_parallelism().map_or(4, |x| x.get()) > 1 {
            assert!(matches!(batch(1), Err(Stop::Cancelled)));
        }
        drop(search);
        fs::remove_file(dir.join("synth.json")).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn paired_round_uses_only_new_inputs_and_preserves_trial_labels() {
        let dir = create_run_dir(&std::env::temp_dir(), "paired_batch").unwrap();
        let mut search = Search::new(Objective::MinimumArea, &dir, true)
            .ok()
            .unwrap()
            .unwrap();
        let (tx, _rx) = mpsc::channel();
        let cancel = AtomicBool::new(false);
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &cancel,
        };
        let gold = dir.join("synth.json");
        fs::write(&gold, "unchanged synthesis").unwrap();
        for (index, t) in search.trials.iter_mut().enumerate() {
            t.ready_for_placement = true;
            if index < 2 {
                continue;
            }
            // Two placements from the same original mapping must never
            // route its synthesis file or be reported under the same label.
            t.kind = Mapping::Standard;
            t.netlist = gold.clone();
            t.result.mapping = format!("Standard + alternative {index}");
            let input = t.dir.join("route_input.json");
            fs::write(&input, &t.result.mapping).unwrap();
            t.paired_input = Some(input);
        }
        let schedule = |first| {
            search
                .batch(
                    &ctx,
                    1,
                    first,
                    |folder, input| {
                        assert_eq!(input, folder.join("route_input.json"));
                        input.to_owned()
                    },
                    |seed, total, label, folder, input, _, results| {
                        assert_eq!((seed, total), (1, 2));
                        assert_eq!(fs::read_to_string(input).unwrap(), label);
                        results.lock().unwrap().push(SeedOut {
                            seed,
                            end: ProcEnd::Exited(0),
                            secs: 0.1,
                            mhz: Some(1.),
                            timer: None,
                            out: folder.join("s1.fasm"),
                            json: folder.join("post"),
                            log: folder.join("log"),
                        });
                    },
                )
                .ok()
                .unwrap()
        };
        // Zero or one variant stays on the per-mapping seed path.
        assert!(schedule(4).is_empty());
        assert!(schedule(3).is_empty());
        let result = schedule(2);
        if std::thread::available_parallelism().map_or(4, |x| x.get()) > 1 {
            assert_eq!(result.len(), 2);
            for trial in &search.trials[2..] {
                assert_eq!(result[&trial.dir].len(), 1);
            }
        } else {
            assert!(result.is_empty());
        }
        assert_eq!(fs::read_to_string(&gold).unwrap(), "unchanged synthesis");
        drop(search);
        fs::remove_file(gold).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn objective_keys_and_budget() {
        assert_eq!(Objective::default(), Objective::Performance);
        for (mode, count) in Objective::ALL.into_iter().zip([0, 2, 4, 3, 0]) {
            assert_eq!(Objective::parse(mode.key()), Some(mode));
            assert_eq!(Mapping::for_objective(mode).len(), count);
            assert_eq!(Mapping::artix_mappings(mode).len(), count);
        }
        assert!(Objective::parse("undefined").is_none());
    }

    // The smallest mapping is the narrow one. Fake only the external
    // router so file promotion and the search stopping rule are both tested.
    fn select(speeds: [Option<f64>; 3], fail_first: bool, expected: usize, attempts: usize) {
        let dir = create_run_dir(&std::env::temp_dir(), "objective_test").unwrap();
        let mut search = Search::new(Objective::Automatic, &dir, false)
            .ok()
            .unwrap()
            .unwrap();
        let (tx, _rx) = mpsc::channel();
        let cancel = AtomicBool::new(false);
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &cancel,
        };
        for (i, trial) in search.trials.iter_mut().enumerate() {
            trial.result.cells = Some(100 - i as u64 * 10);
            let name = trial.kind.label();
            fs::write(&trial.netlist, name).unwrap();
            fs::write(trial.netlist.with_file_name("synth.log"), name).unwrap();
        }
        search.trials.sort_by_key(|t| t.result.cells);
        let mut count = 0;
        let (routes, _, report) = search
            .choose(
                &ctx,
                Objective::Automatic,
                50.0,
                &dir,
                None,
                |_, _| Ok(Batch::new()),
                |folder, net, _| {
                    let index = count;
                    count += 1;
                    if fail_first && index == 0 {
                        return vec![];
                    }
                    let write = |name: &str| {
                        let file = folder.join(name);
                        fs::copy(net, &file).unwrap();
                        file
                    };
                    vec![SeedOut {
                        seed: 1,
                        end: ProcEnd::Exited(0),
                        secs: 0.1,
                        mhz: speeds[index],
                        timer: None,
                        out: write("s1.config"),
                        json: write("s1_post.json"),
                        log: write("s1.log"),
                    }]
                },
            )
            .ok()
            .unwrap();
        assert_eq!(attempts, count);
        assert_eq!(report.selected, search.trials[expected].kind.label());
        drop(search);
        for file in [
            "synth.json",
            "synth.log",
            "s1.config",
            "s1_post.json",
            "s1.log",
        ] {
            assert_eq!(fs::read_to_string(dir.join(file)).unwrap(), report.selected);
        }
        assert!(routes[0].out.is_file() && !dir.join("mapping_trials").exists());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn stops_at_the_smallest_pass_and_promotes_all_its_files() {
        select([Some(44.0), Some(50.0), Some(61.0)], false, 1, 2);
        select([Some(51.0), Some(70.0), Some(60.0)], false, 0, 1);
    }

    #[test]
    fn missing_clock_and_failed_routes_do_not_mask_a_measured_result() {
        select([None, Some(55.0), Some(60.0)], true, 1, 2);
        select([None, Some(45.0), Some(41.0)], false, 1, 3);
        select([Some(41.0), Some(45.0), Some(49.0)], false, 2, 3);
        select([None, None, None], false, 0, 3);
    }
}
