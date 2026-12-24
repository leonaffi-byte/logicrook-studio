// SPDX-License-Identifier: MPL-2.0
//! Vary placement refinement across the existing seed budget. Each trial
//! still runs the full placer, router and static timing analysis.
use super::*;
use std::io::{self, BufWriter, Write};

/// Number of parallel placement trials selected by the effort preset or manual override.
pub fn seed_count(flow: &str, effort: &str, requested: u32) -> u32 {
    if requested > 0 {
        return requested;
    }
    match (flow, effort) {
        ("ice40", "fast") => 4,
        ("ice40", "high") => 16,
        ("ice40", _) => 8,
        (_, "fast") => 2,
        (_, "high") => 8,
        (_, _) => 4,
    }
}

// Keep the existing batch on machines with unknown capacity. Larger
// searches can run up to two batches together. Leave at least half the
// available memory outside the estimate for the extra concurrency.
const MIB: u64 = 1024 * 1024;

fn job_limit(
    flow: &str,
    pending: usize,
    cpus: usize,
    capacity: impl FnOnce() -> Option<(u64, u64)>,
) -> usize {
    let normal = if flow == "ice40" { 8 } else { 4 };
    let limit = pending.min(cpus.max(1)).min(normal * 2);
    if limit <= normal {
        return limit;
    }
    let Some((available, netlist)) = capacity() else {
        return normal;
    };
    // Device tables dominate on small designs. Allow additional workspace
    // proportional to synthesis output for dense designs and routing graphs.
    let tables = if flow == "ice40" {
        192 * MIB
    } else {
        512 * MIB
    };
    let estimate = tables.saturating_add(netlist.saturating_mul(128));
    let affordable = available / 2 / estimate;
    affordable.clamp(normal as u64, limit as u64) as usize
}

pub(super) fn jobs(flow: &str, pending: usize, netlist: &Path) -> usize {
    let cpus = std::thread::available_parallelism().map_or(4, |n| n.get());
    job_limit(flow, pending, cpus, || {
        Some((available_memory()?, fs::metadata(netlist).ok()?.len()))
    })
}

#[cfg(windows)]
pub(super) fn available_memory() -> Option<u64> {
    use windows_sys::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};
    let mut status = MEMORYSTATUSEX {
        dwLength: std::mem::size_of::<MEMORYSTATUSEX>() as u32,
        ..Default::default()
    };
    // SAFETY: The structure has the required size and is writable for this call.
    let ok = unsafe { GlobalMemoryStatusEx(&mut status) };
    (ok != 0).then_some(status.ullAvailPhys.min(status.ullAvailPageFile))
}

#[cfg(target_os = "linux")]
pub(super) fn available_memory() -> Option<u64> {
    let info = fs::read_to_string("/proc/meminfo").ok()?;
    let mem = info
        .lines()
        .find_map(|line| line.strip_prefix("MemAvailable:"))?;
    let available = mem
        .split_whitespace()
        .next()?
        .parse::<u64>()
        .ok()?
        .checked_mul(1024)?;
    // MemAvailable may describe the host. Respect tighter cgroup v2
    // limits, including ancestors. Keep the old limits on unknown setups.
    let groups = fs::read_to_string("/proc/self/cgroup").ok()?;
    let path = groups.lines().find_map(|line| line.strip_prefix("0::/"))?;
    cgroup_available(available, Path::new("/sys/fs/cgroup"), Path::new(path))
}

#[cfg(any(target_os = "linux", test))]
fn cgroup_available(mut available: u64, root: &Path, group: &Path) -> Option<u64> {
    if group
        .components()
        .any(|c| !matches!(c, Component::Normal(_)))
    {
        return None;
    }
    for path in group.ancestors() {
        let dir = root.join(path);
        let max = match fs::read_to_string(dir.join("memory.max")) {
            Ok(max) => max,
            Err(e)
                if e.kind() == std::io::ErrorKind::NotFound
                    && dir == root
                    && dir.join("cgroup.controllers").is_file() =>
            {
                continue
            }
            Err(_) => return None,
        };
        if max.trim() == "max" {
            continue;
        }
        let limit = max.trim().parse::<u64>().ok()?;
        let usage = fs::read_to_string(dir.join("memory.current")).ok()?;
        available = available.min(limit.saturating_sub(usage.trim().parse().ok()?));
    }
    Some(available)
}

#[cfg(not(any(windows, target_os = "linux")))]
pub(super) fn available_memory() -> Option<u64> {
    None
}

// Trellis stores the part comment in the bitstream header. On Linux a CR
// from a Windows text configuration becomes an extra header byte. Keep
// the winning configuration portable so repacking reproduces the image.
fn copy_config(mut src: impl BufRead, mut dst: impl Write) -> io::Result<()> {
    let mut line = Vec::new();
    while src.read_until(b'\n', &mut line)? != 0 {
        if line.ends_with(b"\r\n") {
            line.truncate(line.len() - 2);
            line.push(b'\n');
        }
        dst.write_all(&line)?;
        line.clear();
    }
    dst.flush()
}

pub(super) fn save_route(src: &Path, dst: &Path) -> io::Result<()> {
    if cfg!(windows) && dst.extension().is_some_and(|ext| ext == "config") {
        let input = BufReader::new(fs::File::open(src)?);
        copy_config(input, BufWriter::new(fs::File::create(dst)?))
    } else {
        fs::copy(src, dst).map(|_| ())
    }
}

// Classify the synthesized top once. DSP trials keep their own packing
// options even when the surrounding arithmetic also has carry chains.
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub(super) enum Resources {
    Logic,
    Carry,
    UltraCarry,
    Multiplier,
    MachXo { logic: usize, block_ram: bool },
    Ecp5Medium { block_ram: bool },
}

impl Resources {
    pub(super) fn detect(flow: &str, device: &str, cells: &Value) -> Self {
        if matches!(flow, "machxo2" | "ecp5") {
            // Count real logic primitives, not aliases, scope metadata or buffers.
            let mut logic = 0;
            let mut block_ram = false;
            let mut carry = false;
            if let Some(cells) = cells.as_object() {
                for cell in cells.values() {
                    match cell["type"].as_str() {
                        Some("LUT4" | "TRELLIS_FF") => logic += 1,
                        Some("DP8KC" | "PDPW8KC") if flow == "machxo2" => block_ram = true,
                        Some("DP16KD" | "PDPW16KD") if flow == "ecp5" => block_ram = true,
                        Some("CCU2C") => carry = true,
                        Some("MULT18X18D" | "SB_MAC16") if flow == "ecp5" => {
                            return Self::Multiplier
                        }
                        _ => {}
                    }
                }
            }
            if flow == "machxo2" {
                return Self::MachXo { logic, block_ram };
            }
            // Larger ECP5 netlists have their own annealing schedule in
            // the placer. Leave that schedule and very small designs alone.
            // Carry chains without RAM benefit from the wider search too.
            return if (512..2048).contains(&logic) && (block_ram || !carry) {
                Self::Ecp5Medium { block_ram }
            } else {
                Self::Logic
            };
        }
        let mut resources = Self::Logic;
        let mut luts = 0;
        if let Some(cells) = cells.as_object() {
            for cell in cells.values() {
                match cell["type"].as_str() {
                    Some("SB_MAC16" | "MULT18X18D") => return Self::Multiplier,
                    Some("MULT18X18") if flow == "nexus" => return Self::Multiplier,
                    Some("SB_CARRY") => resources = Self::Carry,
                    Some("SB_LUT4") => luts += 1,
                    _ => {}
                }
            }
        }
        // The Ultra placer has a shorter refinement pass for fixed-pin
        // cascades. Keep the ordinary carry search for small designs and
        // large netlists where the additional constraints may hurt routing.
        if flow == "ice40"
            && resources == Self::Carry
            && matches!(device, "u1k" | "u2k" | "u4k" | "ul1k" | "up3k" | "up5k")
            && (512..2048).contains(&luts)
        {
            Self::UltraCarry
        } else {
            resources
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub(super) enum Profile {
    IceTiming {
        cascade: Option<&'static str>,
        exponent: Option<u8>,
        timing_weight: Option<u8>,
        visit_factor: Option<&'static str>,
    },
    IceCascade(&'static str),
    Refine {
        temperature: &'static str,
        rounds: u8,
    },
}

impl Profile {
    pub(super) fn select(
        flow: &str,
        seed: u32,
        count: u32,
        resources: Resources,
        effort: &str,
    ) -> Option<Self> {
        // The external Himbaechel router has no LogicRook-specific command flags.
        if crate::core::is_series7(flow) || matches!(flow, "gowin" | "gatemate" | "cyclonev") {
            return None;
        }
        let dsp = resources == Resources::Multiplier;
        if flow == "ice40" {
            // A short manual run uses only standard placements.
            if count < 4 {
                return None;
            }
            // Compare a selective and a broader LUT cascade pass in the
            // first four DSP trials, keeping two ordinary placements. Keep
            // the same prefix when switching between effort presets.
            if dsp && seed == 3 {
                return Some(Self::IceCascade("0.7"));
            }
            if dsp && seed % 4 == 0 {
                return Some(Self::IceCascade("0.6"));
            }
            // Keep seed one at the default settings. On Ultra, bias two
            // additional trials toward shorter connections before refinement.
            // Use the ordinary timing weight on the wider cascade search.
            use Resources::{Carry, UltraCarry};
            let (cascade, exponent, timing_weight, visit_factor) = match (resources, seed) {
                (UltraCarry, 2) => (Some("0.7"), None, Some(3), Some("1")),
                (UltraCarry, 5) => (Some("0.7"), None, Some(5), Some("1")),
                (UltraCarry, 6) => (Some("0.6"), None, None, Some("1")),
                (Carry | UltraCarry, 3) => (Some("0.6"), None, None, None),
                (Carry | UltraCarry, 4) => (Some("0.6"), Some(3), None, Some("1.6")),
                (Carry | UltraCarry, 7) => (None, Some(3), None, None),
                (Carry | UltraCarry, 8) => (Some("0.9"), None, None, Some("1")),
                _ => {
                    let exponent = match seed % 8 {
                        3 | 0 => 3,
                        4 | 7 => 4,
                        _ => return None,
                    };
                    let limit = (resources == Resources::Logic && seed <= 8).then_some("1");
                    (None, Some(exponent), None, limit)
                }
            };
            return Some(Self::IceTiming {
                cascade,
                exponent,
                timing_weight,
                visit_factor,
            });
        }
        // High must include Normal's candidates. Otherwise seed three (or
        // every DSP seed) can change settings and lose the fastest route.
        // Keep the extra four trials on the original High profiles.
        let extend_normal = flow == "ecp5" && effort == "high" && count == 8 && seed <= 4;
        let slot = ((seed - 1) % 4) as usize;
        let (temperature, rounds) = if count == 1 {
            ("0.05", 2)
        } else if flow == "nexus" && seed <= 4 {
            // Keep a deeper reroute on trial three. On the last Normal trial
            // spend the multiplier budget on a wider placement refinement.
            let last = if dsp { ("0.0009", 2) } else { ("0.0001", 2) };
            [("0.0002", 2), ("0.0008", 2), ("0.0003", 4), last][slot]
        } else if flow == "ecp5" && dsp && (effort != "high" || extend_normal) && seed <= 4 {
            // Repeated critical reroutes are expensive on multiplier paths.
            // High runs them on the four additional trials.
            (["0.002", "0.00001", "0.0001", "0.0003"][slot], 0)
        } else {
            let standard = ("0.05", 2);
            let cool = ("0.001", 4);
            let mut profiles = [cool, ("0.005", 2), standard, ("0.0001", 4)];
            match (flow, resources) {
                ("nexus", _) => profiles.swap(0, 2),
                // Keep the same prefix as effort increases. Block RAMs
                // have fewer legal locations and need a wider search.
                ("ecp5", Resources::Ecp5Medium { block_ram }) if seed <= 4 => {
                    profiles = if block_ram {
                        [("0.0008", 2), ("0.0008", 2), ("0.0009", 4), ("0.0001", 4)]
                    } else {
                        [("0.0005", 4), ("0.0002", 4), ("0.0005", 4), ("0.0001", 4)]
                    };
                }
                // On logic-only ECP5 designs try the intermediate
                // temperature with both normal and extra rerouting.
                ("ecp5", _) if !dsp && (extend_normal || (count == 4 && effort == "default")) => {
                    profiles[2] = ("0.005", 4);
                }
                ("machxo2", _) => {
                    // Move costs are normalized by the total cost of the design.
                    // On larger designs a hot start can undo the initial placement
                    // and leave substantial congestion for the router. Keep a wider
                    // search for block RAMs, which have fewer legal locations.
                    profiles = match resources {
                        Resources::MachXo { logic, block_ram } if seed <= 4 && logic >= 2048 => {
                            let last = if block_ram { "0.0002" } else { "0.00008" };
                            [("0.00001", 2), ("0.00002", 2), ("0.00004", 2), (last, 2)]
                        }
                        Resources::MachXo { logic, block_ram } if seed <= 4 && logic >= 512 => {
                            let third = if block_ram { standard } else { ("0.001", 2) };
                            [cool, ("0.0002", 2), third, ("0.0001", 2)]
                        }
                        // Small designs and the extra High trials retain both
                        // standard refinements and the longer first reroute.
                        _ => [cool, ("0.005", 2), standard, standard],
                    };
                }
                _ => {}
            }
            profiles[slot]
        };
        Some(Self::Refine {
            temperature,
            rounds,
        })
    }

    pub(super) fn apply(self, cmd: &mut Command) {
        match self {
            Self::IceTiming {
                cascade,
                exponent,
                timing_weight,
                visit_factor,
            } => {
                if let Some(threshold) = cascade {
                    cmd.args(["--lut-cascade", "--lut-cascade-crit", threshold]);
                }
                if let Some(exp) = exponent {
                    cmd.arg("--placer-heap-critexp").arg(exp.to_string());
                }
                if let Some(weight) = timing_weight {
                    cmd.arg("--placer-heap-timingweight").arg(weight.to_string());
                }
                if let Some(factor) = visit_factor {
                    cmd.args(["--router1-visit-factor", factor]);
                }
            }
            Self::IceCascade(criticality) => {
                cmd.args([
                    "--lut-cascade",
                    "--lut-cascade-crit",
                    criticality,
                    "--router1-visit-factor",
                    "1.2",
                    "--router1-ripup-penalty",
                    "4",
                    "--carry-absorb-multi",
                    "--lut-ff-copy",
                ]);
            }
            Self::Refine {
                temperature,
                rounds,
            } => {
                cmd.args(["--placer-refine-temp", temperature, "--router1-crit-rounds"])
                    .arg(rounds.to_string());
            }
        }
    }

    pub(super) fn description(self) -> String {
        match self {
            Self::IceTiming {
                cascade,
                exponent,
                timing_weight,
                visit_factor,
            } => {
                let placement = match cascade {
                    Some(threshold) => format!("LUT cascade threshold {threshold}"),
                    None => "Timing-driven placement".to_owned(),
                };
                let mut details = vec![placement];
                if let Some(exp) = exponent {
                    details.push(format!("criticality exponent {exp}"));
                }
                if let Some(weight) = timing_weight {
                    details.push(format!("timing weight {weight}"));
                }
                if let Some(factor) = visit_factor {
                    details.push(format!("route search factor {factor}"));
                }
                if cascade.is_some() {
                    details.push("standard carry packing".to_owned());
                }
                details.join(" · ")
            }
            Self::IceCascade(criticality) => {
                format!("LUT cascade threshold {criticality} · carry absorption · LUT duplication")
            }
            Self::Refine {
                temperature,
                rounds,
            } => {
                format!("Refinement temperature {temperature} · {rounds} critical reroute rounds")
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn routing_jobs_fit_the_pending_work_cpu_and_memory_budgets() {
        let roomy = || Some((16_384 * MIB, MIB));
        for (flow, normal) in [("ice40", 8), ("nexus", 4), ("ecp5", 4), ("machxo2", 4)] {
            // No system probes for small searches, including resumed builds.
            for n in 0..=normal {
                assert_eq!(job_limit(flow, n, 28, || unreachable!()), n);
            }
            assert_eq!(job_limit(flow, 256, 1, || unreachable!()), 1);
            assert_eq!(job_limit(flow, 256, 28, roomy), normal * 2);
            assert_eq!(job_limit(flow, 256, normal + 1, roomy), normal + 1);
            assert_eq!(job_limit(flow, normal + 1, 28, roomy), normal + 1);
            assert_eq!(job_limit(flow, 256, 28, || None), normal);
            assert_eq!(job_limit(flow, 256, 28, || Some((0, MIB))), normal);
            assert_eq!(
                job_limit(flow, 256, 28, || Some((8192 * MIB, u64::MAX))),
                normal
            );
        }
        assert_eq!(job_limit("nexus", 8, 28, || Some((7680 * MIB, MIB))), 6);
        assert_eq!(
            job_limit("nexus", 8, 28, || Some((7680 * MIB, 16 * MIB))),
            4
        );
    }

    #[test]
    fn routing_memory_accounts_for_parent_cgroup_usage() {
        let root = new_run_dir("routing_memory").unwrap();
        let group = Path::new("user/build");
        fs::create_dir_all(root.join(group)).unwrap();
        fs::write(root.join("cgroup.controllers"), "memory").unwrap();
        fs::write(root.join("user/memory.max"), "5000\n").unwrap();
        fs::write(root.join("user/memory.current"), "3000\n").unwrap();
        fs::write(root.join(group).join("memory.max"), "max\n").unwrap();
        assert_eq!(cgroup_available(8000, &root, group), Some(2000));
        assert_eq!(cgroup_available(1000, &root, group), Some(1000));
        fs::write(root.join(group).join("memory.max"), "1500\n").unwrap();
        assert_eq!(cgroup_available(8000, &root, group), None);
        fs::write(root.join(group).join("memory.current"), "1800\n").unwrap();
        assert_eq!(cgroup_available(8000, &root, group), Some(0));
        assert_eq!(cgroup_available(8000, &root, Path::new("../other")), None);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn automatic_seed_counts_track_family_and_effort() {
        for (flow, expected) in [
            ("ice40", [4, 8, 16]),
            ("ecp5", [2, 4, 8]),
            ("machxo2", [2, 4, 8]),
            ("nexus", [2, 4, 8]),
        ] {
            for (effort, count) in ["fast", "default", "high"].into_iter().zip(expected) {
                assert_eq!(seed_count(flow, effort, 0), count);
                assert_eq!(seed_count(flow, effort, 3), 3);
            }
        }
    }

    #[test]
    fn machxo_counts_only_logic_and_preserves_the_search_budget() {
        use serde_json::json;
        let mut cells = json!({
            "scope": {"type":"$scopeinfo"}, "buf": {"type":"$buf"},
            "mem": {"type":"DP8KC"}, "carry": {"type":"CCU2D"}
        });
        let trial =
            |resources, seed, count| Profile::select("machxo2", seed, count, resources, "default");
        let profile = |temperature, rounds| {
            Some(Profile::Refine {
                temperature,
                rounds,
            })
        };
        let standard = profile("0.05", 2);
        for i in 1..=2048 {
            cells[i.to_string()] = json!({"type": if i % 2 == 0 {"LUT4"} else {"TRELLIS_FF"}});
            if !matches!(i, 511 | 512 | 2047 | 2048) {
                continue;
            }
            let resources = Resources::detect("machxo2", "", &cells);
            assert_eq!(
                resources,
                Resources::MachXo {
                    logic: i,
                    block_ram: true
                }
            );
            assert_eq!(trial(resources, 1, 1), standard);
            let expected = if i < 512 {
                [profile("0.001", 4), profile("0.005", 2), standard, standard]
            } else if i < 2048 {
                [
                    profile("0.001", 4),
                    profile("0.0002", 2),
                    standard,
                    profile("0.0001", 2),
                ]
            } else {
                [
                    profile("0.00001", 2),
                    profile("0.00002", 2),
                    profile("0.00004", 2),
                    profile("0.0002", 2),
                ]
            };
            for count in [2, 3, 4, 8] {
                for seed in 1..=count {
                    let actual = trial(resources, seed, count);
                    if seed <= 4 {
                        assert_eq!(actual, expected[seed as usize - 1]);
                    } else {
                        assert_eq!(actual, trial(Resources::Logic, seed, count));
                    }
                }
            }
        }
        cells["mem"]["type"] = json!("PDPW8KC");
        assert_eq!(
            trial(Resources::detect("machxo2", "", &cells), 4, 8),
            profile("0.0002", 2)
        );
        cells.as_object_mut().unwrap().remove("mem");
        assert_eq!(
            trial(Resources::detect("machxo2", "", &cells), 4, 4),
            profile("0.00008", 2)
        );
        cells.as_object_mut().unwrap().remove("2048");
        assert_eq!(
            trial(Resources::detect("machxo2", "", &cells), 3, 4),
            profile("0.001", 2)
        );
        assert_eq!(
            Resources::detect("ecp5", "", &cells),
            Resources::Ecp5Medium { block_ram: false }
        );
    }

    #[test]
    fn trellis_config_preserves_data_and_normalizes_only_crlf() {
        let mut result = Vec::new();
        copy_config(
            &b".comment Part: X\r\n\r\n.tile A\nraw\rdata\xff"[..],
            &mut result,
        )
        .unwrap();
        assert_eq!(result, b".comment Part: X\n\n.tile A\nraw\rdata\xff");
    }

    #[test]
    fn ultra_carry_search_depends_on_device_size_and_dsp_usage() {
        use serde_json::json;
        let mut cells = json!({"pad": {"type": "SB_IO"}});
        for i in 1..=2048 {
            cells[i.to_string()] = json!({"type": "SB_LUT4"});
            if i == 511 {
                cells["chain"] = json!({"type": "SB_CARRY"});
            }
            if matches!(i, 511 | 512 | 2047 | 2048) {
                let expected = if (512..2048).contains(&i) {
                    Resources::UltraCarry
                } else {
                    Resources::Carry
                };
                for device in ["ul1k", "u1k", "u2k", "u4k", "up3k", "up5k"] {
                    assert_eq!(Resources::detect("ice40", device, &cells), expected);
                }
                for device in ["hx1k", "lp4k", "lm4k"] {
                    assert_eq!(Resources::detect("ice40", device, &cells), Resources::Carry);
                }
            }
        }
        cells.as_object_mut().unwrap().remove("2048");
        cells["mac"] = json!({"type": "SB_MAC16"});
        assert_eq!(Resources::detect("ice40", "up5k", &cells), Resources::Multiplier);
        cells.as_object_mut().unwrap().remove("mac");
        cells.as_object_mut().unwrap().remove("chain");
        assert_eq!(Resources::detect("ice40", "u2k", &cells), Resources::Logic);
    }

    #[test]
    fn ultra_carry_changes_only_three_trials_and_reports_the_weights() {
        let select = |class, seed, count| Profile::select("ice40", seed, count, class, "default");
        for count in 1..=16 {
            for seed in 1..=count {
                let trial = select(Resources::UltraCarry, seed, count);
                if count < 4 || !matches!(seed, 2 | 5 | 6) {
                    assert_eq!(trial, select(Resources::Carry, seed, count));
                    continue;
                }
                let profile = trial.unwrap();
                let mut cmd = Command::new("nextpnr-ice40");
                profile.apply(&mut cmd);
                let threshold = if seed == 6 { "0.6" } else { "0.7" };
                let mut args = vec!["--lut-cascade", "--lut-cascade-crit", threshold];
                if seed != 6 {
                    let weight = if seed == 2 { "3" } else { "5" };
                    args.extend(["--placer-heap-timingweight", weight]);
                    assert!(profile.description().contains(&format!("timing weight {weight}")));
                }
                args.extend(["--router1-visit-factor", "1"]);
                assert_eq!(cmd.get_args().collect::<Vec<_>>(), args);
            }
        }
    }

    #[test]
    fn ice40_carry_trials_keep_the_fast_prefix_and_dsp_precedence() {
        use serde_json::json;
        let mut cells = json!({"lut": {"type": "SB_LUT4"}});
        assert_eq!(Resources::detect("ice40", "hx1k", &cells), Resources::Logic);
        cells["carry"] = json!({"type": "SB_CARRY"});
        assert_eq!(Resources::detect("ice40", "hx1k", &cells), Resources::Carry);
        let select =
            |seed, count| Profile::select("ice40", seed, count, Resources::Carry, "default");
        for count in 1..4 {
            for seed in 1..=count {
                assert_eq!(select(seed, count), None);
            }
        }
        for (count, effort) in [(4, "fast"), (8, "default"), (16, "high")] {
            assert_eq!(select(1, count), None);
            assert_eq!(select(2, count), None);
            for (seed, threshold) in [(3, "0.6"), (4, "0.6"), (8, "0.9")] {
                if seed > count {
                    continue;
                }
                let profile =
                    Profile::select("ice40", seed, count, Resources::Carry, effort).unwrap();
                let mut expected = vec!["--lut-cascade", "--lut-cascade-crit", threshold];
                if seed == 4 {
                    expected.extend(["--placer-heap-critexp", "3"]);
                    assert!(profile.description().contains("exponent 3"));
                }
                if seed != 3 {
                    let factor = if seed == 4 { "1.6" } else { "1" };
                    expected.extend(["--router1-visit-factor", factor]);
                    assert!(profile
                        .description()
                        .contains(&format!("route search factor {factor}")));
                }
                let mut cmd = Command::new("nextpnr-ice40");
                profile.apply(&mut cmd);
                assert_eq!(cmd.get_args().collect::<Vec<_>>(), expected);
                assert!(profile.description().contains(threshold));
            }
        }
        assert_eq!(select(5, 8), None);
        assert_eq!(select(6, 8), None);
        assert_eq!(
            select(7, 8),
            Some(Profile::IceTiming {
                cascade: None,
                exponent: Some(3),
                timing_weight: None,
                visit_factor: None
            })
        );
        cells["mac"] = json!({"type": "SB_MAC16"});
        assert_eq!(Resources::detect("ice40", "hx1k", &cells), Resources::Multiplier);
        assert_eq!(
            Profile::select("ice40", 3, 8, Resources::detect("ice40", "hx1k", &cells), "default"),
            Some(Profile::IceCascade("0.7"))
        );
    }

    #[test]
    fn ice40_keeps_standard_trials_and_varies_timing_weight() {
        assert_eq!(
            Profile::select("ice40", 1, 8, Resources::Multiplier, "normal"),
            None
        );
        assert_eq!(
            Profile::select("ice40", 8, 8, Resources::Multiplier, "normal"),
            Some(Profile::IceCascade("0.6"))
        );
        for count in [4, 8, 16] {
            for (seed, threshold) in [(3, "0.7"), (4, "0.6")] {
                let profile =
                    Profile::select("ice40", seed, count, Resources::Multiplier, "fast").unwrap();
                let mut cmd = Command::new("nextpnr-ice40");
                profile.apply(&mut cmd);
                let args: Vec<_> = cmd.get_args().collect();
                assert!(args
                    .windows(2)
                    .any(|a| a == ["--lut-cascade-crit", threshold]));
                assert!(profile.description().contains(threshold));
            }
        }
        for count in 1..4 {
            for seed in 1..=count {
                assert_eq!(
                    Profile::select("ice40", seed, count, Resources::Logic, "normal"),
                    None
                );
            }
        }
        for seed in 1..=16 {
            let mut cmd = Command::new("nextpnr-ice40");
            if let Some(profile) = Profile::select("ice40", seed, 16, Resources::Logic, "high") {
                profile.apply(&mut cmd);
            }
            let args: Vec<_> = cmd.get_args().collect();
            let expected = [0, 0, 3, 4, 0, 0, 4, 3][(seed as usize - 1) % 8];
            if expected == 0 {
                assert!(args.is_empty());
            } else {
                assert_eq!(args[..2], ["--placer-heap-critexp", &expected.to_string()]);
                if seed <= 8 {
                    assert_eq!(args[2..], ["--router1-visit-factor", "1"]);
                } else {
                    assert_eq!(args.len(), 2);
                }
            }
        }
    }

    #[test]
    fn ice40_smaller_budgets_keep_the_same_search_settings() {
        for class in [Resources::Carry, Resources::UltraCarry, Resources::Logic, Resources::Multiplier] {
            for seed in 1..=8 {
                let high = Profile::select("ice40", seed, 16, class, "high");
                assert_eq!(high, Profile::select("ice40", seed, 8, class, "default"));
                if seed <= 4 {
                    assert_eq!(high, Profile::select("ice40", seed, 4, class, "fast"));
                }
            }
        }
    }

    #[test]
    fn automatic_effort_preserves_every_earlier_profile() {
        for flow in ["ice40", "ecp5", "machxo2", "nexus"] {
            for resource in [
                Resources::Logic,
                Resources::Carry,
                Resources::Multiplier,
                Resources::Ecp5Medium { block_ram: false },
                Resources::Ecp5Medium { block_ram: true },
                Resources::MachXo {
                    logic: 600,
                    block_ram: false,
                },
                Resources::MachXo {
                    logic: 600,
                    block_ram: true,
                },
                Resources::MachXo {
                    logic: 3000,
                    block_ram: false,
                },
                Resources::MachXo {
                    logic: 3000,
                    block_ram: true,
                },
            ] {
                for effort in ["fast", "default"] {
                    let earlier = seed_count(flow, effort, 0);
                    for seed in 1..=earlier {
                        assert_eq!(
                            Profile::select(flow, seed, earlier, resource, effort),
                            Profile::select(
                                flow,
                                seed,
                                seed_count(flow, "high", 0),
                                resource,
                                "high"
                            ),
                            "{flow} {resource:?} {effort} seed {seed}"
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn ecp5_medium_refinement_respects_size_ram_and_multiplier_precedence() {
        use serde_json::json;
        let mut cells = json!({"scope": {"type": "$scopeinfo"}, "mux": {"type": "PFUMX"}});
        let detect = |cells: &Value| Resources::detect("ecp5", "", cells);
        let select = |resource, seed, count| {
            Profile::select("ecp5", seed, count, resource, "default").unwrap()
        };
        let logic = Resources::Ecp5Medium { block_ram: false };
        for n in 1..=2048 {
            cells[n.to_string()] = json!({"type": if n%2==0 {"LUT4"} else {"TRELLIS_FF"}});
            match n {
                511 | 2048 => assert_eq!(detect(&cells), Resources::Logic),
                512 | 2047 => assert_eq!(detect(&cells), logic),
                _ => {}
            }
        }
        cells.as_object_mut().unwrap().remove("2048");
        cells["carry"] = json!({"type":"CCU2C"});
        assert_eq!(detect(&cells), Resources::Logic);
        let profile = |temperature, rounds| Profile::Refine {
            temperature,
            rounds,
        };
        assert_eq!(select(logic, 1, 4), profile("0.0005", 4));
        assert_eq!(select(logic, 2, 4), profile("0.0002", 4));
        assert_eq!(select(logic, 3, 4), profile("0.0005", 4));
        for kind in ["DP16KD", "PDPW16KD"] {
            cells["ram"] = json!({"type":kind});
            let memory = detect(&cells);
            assert_eq!(memory, Resources::Ecp5Medium { block_ram: true });
            assert_eq!(select(memory, 1, 4), profile("0.0008", 2));
            assert_eq!(select(memory, 2, 4), profile("0.0008", 2));
            assert_eq!(select(memory, 3, 4), profile("0.0009", 4));
            for resource in [logic, memory] {
                assert_eq!(select(resource, 4, 4), select(Resources::Logic, 4, 4));
                assert_eq!(select(resource, 1, 1), select(Resources::Logic, 1, 1));
                for seed in 5..=8 {
                    assert_eq!(select(resource, seed, 8), select(Resources::Logic, seed, 8));
                }
            }
        }
        cells["dsp"] = json!({"type":"MULT18X18D"});
        assert_eq!(detect(&cells), Resources::Multiplier);
    }

    #[test]
    fn ecp5_normal_refinement_survives_high_and_preserves_manual_budgets() {
        let select =
            |seed, count, effort| Profile::select("ecp5", seed, count, Resources::Logic, effort);
        let standard = select(1, 1, "default");
        assert_eq!(
            select(3, 4, "default"),
            Some(Profile::Refine {
                temperature: "0.005",
                rounds: 4
            })
        );
        assert_eq!(
            select(2, 4, "default"),
            Some(Profile::Refine {
                temperature: "0.005",
                rounds: 2
            })
        );
        assert_eq!(select(3, 3, "default"), standard);
        assert_eq!(select(3, 8, "high"), select(3, 4, "default"));
        assert_eq!(select(7, 8, "high"), standard);
        assert_eq!(select(3, 8, "default"), standard);
        assert_eq!(select(3, 4, "high"), standard);
        for seed in [1, 2, 4] {
            assert_eq!(select(seed, 4, "default"), select(seed, 4, "high"));
        }
    }

    #[test]
    fn nexus_effort_extends_the_fast_trials_and_keeps_single_seed_standard() {
        let select =
            |seed, count, effort| Profile::select("nexus", seed, count, Resources::Logic, effort);
        let profile = |temperature, rounds| {
            Some(Profile::Refine {
                temperature,
                rounds,
            })
        };
        assert_eq!(select(1, 1, "default"), profile("0.05", 2));
        for (i, expected) in [
            profile("0.0002", 2),
            profile("0.0008", 2),
            profile("0.0003", 4),
            profile("0.0001", 2),
        ]
        .into_iter()
        .enumerate()
        {
            let seed = i as u32 + 1;
            if seed <= 2 {
                assert_eq!(select(seed, 2, "fast"), expected);
            }
            assert_eq!(select(seed, 4, "default"), expected);
            assert_eq!(select(seed, 8, "high"), expected);
        }
        assert_eq!(select(5, 8, "high"), profile("0.05", 2));

        let cells = serde_json::json!({"dsp": {"type": "MULT18X18"}});
        let dsp = Resources::detect("nexus", "", &cells);
        assert_eq!(dsp, Resources::Multiplier);
        assert_eq!(Resources::detect("ecp5", "", &cells), Resources::Logic);
        for (count, effort) in [(1, "default"), (2, "fast"), (4, "default"), (8, "high")] {
            for seed in 1..=count {
                let expected = if seed == 4 {
                    profile("0.0009", 2)
                } else {
                    select(seed, count, effort)
                };
                assert_eq!(Profile::select("nexus", seed, count, dsp, effort), expected);
            }
        }
    }

    #[test]
    fn routing_profiles_respect_single_seed_and_high_effort() {
        assert_eq!(
            Profile::select("ice40", 1, 8, Resources::Logic, "normal"),
            None
        );
        let select = |seed, count, effort| {
            Profile::select("ecp5", seed, count, Resources::Multiplier, effort).unwrap()
        };
        let rounds = |p| match p {
            Profile::Refine { rounds, .. } => rounds,
            _ => panic!("expected refinement options"),
        };
        assert_eq!(rounds(select(1, 1, "fast")), 2);
        assert_eq!(rounds(select(1, 4, "normal")), 0);
        assert!(rounds(select(5, 8, "normal")) > 0);
        for seed in 1..=4 {
            assert_eq!(rounds(select(seed, 8, "high")), 0);
            assert!(rounds(select(seed, 4, "high")) > 0);
        }
        for seed in 5..=8 {
            assert!(rounds(select(seed, 8, "high")) > 0);
        }
        assert_eq!(
            Profile::select("machxo2", 3, 4, Resources::Logic, "normal"),
            Some(select(1, 1, "normal"))
        );
    }
}
