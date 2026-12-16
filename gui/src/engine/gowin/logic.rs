// SPDX-License-Identifier: MPL-2.0
//! Pick a routing strategy from the mapped cells. Router2 is faster on
//! substantial logic networks. Fast build can include timed multipliers.
use super::*;

// Keep ABC9's sequential cleanup and choice generation. Minimum area also runs &mfs.
// Prefer area in the cut mapper with two area-flow and four exact recovery
// passes. Yosys expands commas into spaces within this single script token.
pub(in crate::engine) const LUT4_SCRIPT: &str =
    "+&scorr;,&sweep;,&dc2;,&dch,-f,-r;,&if,-W,500,-a,-F,2,-A,4";

pub(in crate::engine) fn eligible(cells: &serde_json::Map<String, Value>, timed_products: bool) -> bool {
    let mut luts = 0;
    for cell in cells.values() {
        match cell["type"].as_str() {
            Some("LUT1" | "LUT2" | "LUT3" | "LUT4") => luts += 1,
            Some("IBUF" | "OBUF" | "VCC" | "GND" | "ALU") => {}
            Some(ty) if ty.starts_with("DFF") => {}
            Some("MULT9X9" | "MULT18X18" | "MULTALU27X18") if timed_products => {}
            _ => return false,
        }
    }
    luts >= 128
}

fn timing_ok(log: &str, target: f64) -> bool {
    !log.contains("Hold/min time violation")
        && !log.contains("using dedicated routing.")
        && parse_pnr_fmax(log).is_some_and(|mhz| mhz.is_finite() && mhz > 0.0 && mhz >= target)
}

// Use the same seed, constraints and grade on retry. Never combine a new
// netlist with a stale resource report from the rejected attempt.
pub(in crate::engine) fn route(
    run: impl Fn(bool) -> ProcOutcome,
    target: f64,
    folder: &Path,
    seed: u32,
    netlist: &Path,
    cancel: &AtomicBool,
) -> ProcOutcome {
    let first = run(true);
    if first.end == ProcEnd::Cancelled || cancel.load(Ordering::Relaxed) {
        return ProcOutcome { end: ProcEnd::Cancelled, output: first.output };
    }
    let report = folder.join(format!("s{seed}.report.json"));
    if first.success() && netlist.is_file() && report.is_file() && timing_ok(&first.output, target) {
        return first;
    }
    let _ = fs::write(folder.join(format!("s{seed}.router2.log")), &first.output);
    for file in [netlist, &report] {
        if let Err(error) = fs::remove_file(file) {
            if error.kind() != std::io::ErrorKind::NotFound {
                return ProcOutcome {
                    end: ProcEnd::Exited(1),
                    output: format!("ERROR: Cannot clear {} before routing retry: {error}", file.display()),
                };
            }
        }
    }
    let mut retry = run(false);
    retry.output.insert_str(0, "LogicRook: Router2 did not produce a timing-clean route. Retried with Router1.\n");
    retry
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    const GOOD: &str = "Info: Max frequency for clock 'clk': 151.24 MHz (PASS at 100.00 MHz)";

    #[test]
    fn only_logic_networks_with_registers_and_standard_io() {
        let mut cells: serde_json::Map<String, Value> = (0..127)
            .map(|i| (i.to_string(), json!({"type":"LUT4"})))
            .collect();
        assert!(!eligible(&cells, false));
        cells.insert("last".into(), json!({"type":"LUT2"}));
        cells.insert("ff".into(), json!({"type":"DFFSE"}));
        assert!(eligible(&cells, false));
        cells.insert("sum".into(), json!({"type":"ALU"}));
        assert!(eligible(&cells, false));
        for ty in ["MULT9X9", "MULT18X18", "MULTALU27X18"] {
            cells.insert("other".into(), json!({"type":ty}));
            assert!(!eligible(&cells, false), "{ty}");
            assert!(eligible(&cells, true), "{ty}");
        }
        for ty in ["RAM16SDP4", "MUX2_LUT5", "IOBUF", "unknown"] {
            cells.insert("other".into(), json!({"type":ty}));
            assert!(!eligible(&cells, false), "{ty}");
            assert!(!eligible(&cells, true), "{ty}");
        }
    }

    #[test]
    fn retry_removes_both_stale_artifacts_and_preserves_the_log() {
        let dir = std::env::temp_dir().join(format!(
            "gowin-route-{}-{}",
            std::process::id(),
            SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()
        ));
        fs::create_dir(&dir).unwrap();
        let netlist = dir.join("s3_post.json");
        let report = dir.join("s3.report.json");
        let attempt = |fast| {
            if fast {
                fs::write(&netlist, "stale netlist").unwrap();
                fs::write(&report, "stale metrics").unwrap();
            } else {
                assert!(!netlist.exists() && !report.exists());
            }
            ProcOutcome {
                end: ProcEnd::Exited(0),
                output: if fast { format!("{GOOD}\nWarning: Hold/min time violation") } else { GOOD.into() },
            }
        };
        let result = route(attempt, 100.0, &dir, 3, &netlist, &AtomicBool::new(false));
        assert!(result.output.contains("Retried with Router1"));
        assert!(timing_ok(&result.output, 100.0));
        let log = dir.join("s3.router2.log");
        assert!(fs::read_to_string(&log).unwrap().contains("Hold/min"));
        fs::remove_file(log).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn cancellation_never_triggers_a_second_attempt() {
        let cancel = AtomicBool::new(false);
        let run = |first: bool| {
            assert!(first);
            ProcOutcome { end: ProcEnd::Cancelled, output: String::new() }
        };
        let result = route(run, 100.0, Path::new("."), 1, Path::new("unused"), &cancel);
        assert_eq!(result.end, ProcEnd::Cancelled);
    }

    #[test]
    fn require_complete_timing_before_accepting_a_route() {
        assert!(timing_ok(GOOD, 100.0));
        assert!(!timing_ok(GOOD, 160.0));
        assert!(!timing_ok("", 0.0));
        for warning in ["Warning: Hold/min time violation", "Failed to route net using dedicated routing."] {
            assert!(!timing_ok(&format!("{GOOD}\n{warning}"), 100.0));
        }
    }
}
