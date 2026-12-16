// SPDX-License-Identifier: MPL-2.0
//! Experimental comparisons run after routing. The result is never a grade,
//! a placement score, a clock limit, or input to a timing verdict.
use crate::core::{GowinChecks, GowinModel, GowinPath, GowinStep};
use std::{fs, path::Path};

pub(crate) fn available(router: &Path) -> bool {
    const PATCH: &[u8] =
        include_bytes!("../../../../patches/nextpnr-gowin/0007-compare-models.patch");
    // installed_router already checked the binary against the manifest.
    router
        .parent()
        .and_then(|dir| fs::read(dir.join("build.json")).ok())
        .and_then(|data| serde_json::from_slice::<serde_json::Value>(&data).ok())
        .is_some_and(|manifest| {
            manifest["patches"]["0007-compare-models.patch"] == crate::chipdb::sha256_hex(PATCH)
        })
}

// These are leads for comparing independently generated timing reports.
// Apicula's record index notes and the older device list are linked from
// results/gowin/README.md. Neither establishes timing for a specific part.
fn hypothesis(die: &str, grade: &str, model: &str) -> Option<&'static str> {
    match (die, grade, model) {
        ("GW1NZ-1", "I2", "10") => Some("I2 typical"),
        ("GW1NZ-1", "I3", "8") => Some("I3 slow"),
        ("GW1NZ-1", "I3", "11") => Some("I3 typical"),
        ("GW2A-18", "ES", "C7/I6") => Some("ES alias"),
        _ => None,
    }
}

// Optional detail from the path reporting patch. Decode identifiers separately
// from numeric fields so escaped Verilog names cannot corrupt the record.
fn identifier(value: &str) -> Option<String> {
    if value == "-" {
        return Some(String::new());
    }
    if !value.is_ascii() || value.len() % 2 != 0 {
        return None;
    }
    let bytes = (0..value.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&value[i..i + 2], 16))
        .collect::<Result<Vec<_>, _>>()
        .ok()?;
    String::from_utf8(bytes)
        .ok()
        .filter(|s| !s.chars().any(char::is_control))
}

fn endpoint(cell: &str, pin: &str) -> Option<String> {
    let cell = identifier(cell)?;
    let pin = identifier(pin)?;
    if cell.is_empty() {
        return None;
    }
    Some(if pin.is_empty() {
        cell
    } else {
        format!("{cell}.{pin}")
    })
}

fn parse_paths(log: &str, rows: &mut [GowinModel]) -> Option<()> {
    let mut lines = log
        .lines()
        .filter_map(|line| {
            let text = line.strip_prefix("Info: Unverified Gowin ")?;
            (text.starts_with("path ") || text.starts_with("step ")).then_some(text)
        })
        .peekable();
    if lines.peek().is_none() {
        return Some(()); // Older comparison routers have only the summary.
    }
    for row in rows {
        let fields = lines.next()?.split_ascii_whitespace().collect::<Vec<_>>();
        let ["path", model, count, clock] = fields[..] else {
            return None;
        };
        let clock = identifier(clock)?;
        let count = count.parse::<usize>().ok()?;
        if model != row.model || clock.is_empty() || count == 0 {
            return None;
        }
        let mut steps = Vec::new();
        let (mut total, mut cells, mut routing) = (0.0, 0.0, 0.0);
        for _ in 0..count {
            let fields = lines.next()?.split_ascii_whitespace().collect::<Vec<_>>();
            let ["step", table, kind, ns, src, output, dst, input, net] = fields[..] else {
                return None;
            };
            let delay_ns = ns.parse::<f64>().ok()?;
            let net = identifier(net)?;
            if table != model || !delay_ns.is_finite() {
                return None;
            }
            match kind {
                "clk-to-q" | "logic" | "setup" => cells += delay_ns,
                "routing" if !net.is_empty() => routing += delay_ns,
                "clk-to-clk" | "clk-skew" | "source" => {}
                _ => return None,
            }
            total += delay_ns;
            steps.push(GowinStep {
                kind: kind.into(),
                delay_ns,
                from: endpoint(src, output)?,
                to: endpoint(dst, input)?,
                net: (!net.is_empty()).then_some(net),
            });
        }
        // The router prints each step and the independent totals to six decimals.
        let tolerance = (count as f64 + 1.0) * 0.00000051;
        for (actual, reported) in [
            (total, row.path_ns),
            (cells, row.cells_ns),
            (routing, row.routing_ns),
        ] {
            if !actual.is_finite() || (actual - reported).abs() > tolerance {
                return None;
            }
        }
        row.critical_path = Some(GowinPath { clock, steps });
    }
    lines.next().is_none().then_some(())
}

// A missing group indicates a pre-margin router. Once present, require
// exactly one complete record per path, including the signed hold check.
fn parse_checks(log: &str, rows: &mut [GowinModel]) -> Option<()> {
    let mut lines = log
        .lines()
        .filter_map(|line| line.strip_prefix("Info: Unverified Gowin checks "))
        .peekable();
    if lines.peek().is_none() {
        return Some(());
    }
    let delay = |s: &str| match s {
        "-" => Some(None),
        _ => s.parse::<f64>().ok().filter(|d| d.is_finite()).map(Some),
    };
    for row in rows {
        let fields = lines.next()?.split_ascii_whitespace().collect::<Vec<_>>();
        let [table, full, half, hold, cell, pin] = fields[..] else {
            return None;
        };
        if table != row.model || row.critical_path.is_none() {
            return None;
        }
        let hold_slack_ns = delay(hold)?;
        let hold_endpoint = match (hold_slack_ns, cell, pin) {
            (None, "-", "-") => None,
            (Some(_), "-", _) | (Some(_), _, "-") | (None, _, _) => return None,
            _ => Some(endpoint(cell, pin)?),
        };
        let checks = GowinChecks {
            full_cycle_ns: delay(full)?,
            half_cycle_ns: delay(half)?,
            hold_slack_ns,
            hold_endpoint,
        };
        // The clock limit from nextpnr must agree with the more restrictive
        // of the two edge relationships. Allow for six-place log rounding.
        let required_ns = 1000.0 / row.model_mhz;
        let period_ns = [checks.full_cycle_ns, checks.half_cycle_ns.map(|d| 2.0 * d)]
            .into_iter()
            .flatten()
            .max_by(f64::total_cmp)?;
        if !required_ns.is_finite()
            || period_ns <= 0.0
            || (period_ns - required_ns).abs() > 0.000002 + 0.000001 * required_ns
        {
            return None;
        }
        row.checks = Some(checks);
    }
    lines.next().is_none().then_some(())
}

pub(crate) fn parse(die: &str, part: &str, log: &str) -> Option<Vec<GowinModel>> {
    let grade = super::parts()
        .find(|p| p.model == die && p.code == part && p.untimed())?
        .speed;
    let models = match die {
        "GW1NZ-1" => ["8", "9", "10", "11"],
        "GW2A-18" => ["A6", "C7/I6", "C8/I7", "C9/I8"],
        _ => return None,
    };
    let mut lines = log
        .lines()
        .filter_map(|line| line.strip_prefix("Info: Unverified Gowin model "));
    let mut rows = Vec::new();
    for expected in models {
        let fields = lines.next()?.split_ascii_whitespace().collect::<Vec<_>>();
        let [name, "MHz", mhz, "path_ns", path, "cells_ns", cells, "routing_ns", wires] =
            fields[..]
        else {
            return None;
        };
        let number = |s: &str| s.parse::<f64>().ok().filter(|v| v.is_finite() && *v >= 0.0);
        let row = GowinModel {
            model: name.into(),
            hypothesis: hypothesis(die, grade, name).map(str::to_owned),
            model_mhz: number(mhz)?,
            path_ns: number(path)?,
            cells_ns: number(cells)?,
            routing_ns: number(wires)?,
            critical_path: None,
            checks: None,
        };
        if name != expected || row.model_mhz == 0.0 || row.path_ns == 0.0 || row.cells_ns == 0.0 {
            return None;
        }
        rows.push(row);
    }
    parse_paths(log, &mut rows)?;
    parse_checks(log, &mut rows)?;
    lines.next().is_none().then_some(rows)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn checks_distinguish_both_edges_and_require_consistent_records() {
        let log = ["8", "9", "10", "11"]
            .map(|m| {
                format!(
                    "Info: Unverified Gowin model {m} MHz 25 path_ns 20 cells_ns 20 routing_ns 0\n\
             Info: Unverified Gowin checks {m} 30 20 -0.125 726567 44\n\
             Info: Unverified Gowin path {m} 1 636c6b\n\
             Info: Unverified Gowin step {m} logic 20 61 41 61 46 -\n"
                )
            })
            .concat();
        let decode = |input: &str| parse("GW1NZ-1", "GW1NZ-ZV1FN32I2", input);
        let rows = decode(&log).unwrap();
        let checks = rows[0].checks.as_ref().unwrap();
        assert_eq!(checks.hold_endpoint.as_deref(), Some("reg.D"));
        assert_eq!(checks.hold_slack_ns, Some(-0.125));
        assert_eq!(checks.setup_slack_ns(25.0), Some(0.0));
        assert_eq!(checks.setup_slack_ns(20.0), Some(5.0));
        assert_eq!(checks.setup_slack_ns(100.0), Some(-20.0));
        for invalid in [0.0, -1.0, f64::NAN, f64::INFINITY] {
            assert_eq!(checks.setup_slack_ns(invalid), None);
        }
        for bad in ["- -", "30 NaN", "41 20", "- 40", "30 10"] {
            assert!(decode(&log.replacen("30 20", bad, 1)).is_none());
        }
        for bad in ["- 726567 44", "NaN 726567 44", "-1 - -", "0 726567 -"] {
            assert!(decode(&log.replacen("-0.125 726567 44", bad, 1)).is_none());
        }
        assert!(decode(&log.replacen("checks 8", "checks 10", 1)).is_none());
        assert!(decode(&log.replacen("checks 8", "other 8", 1)).is_none());
        let half_only = log.replace("30 20 -0.125 726567 44", "- 20 - - -");
        let rows = decode(&half_only).unwrap();
        let checks = rows[0].checks.as_ref().unwrap();
        assert_eq!(checks.setup_slack_ns(50.0), Some(-10.0));
        assert!(checks.hold_slack_ns.is_none() && checks.hold_endpoint.is_none());
        let old = log
            .lines()
            .filter(|l| !l.contains("checks"))
            .collect::<Vec<_>>()
            .join("\n");
        assert!(decode(&old).unwrap().iter().all(|r| r.checks.is_none()));
    }

    #[test]
    fn paths_require_all_four_tables_and_consistent_delays() {
        let log = ["8", "9", "10", "11"]
            .map(|m| {
                format!(
            "Info: Unverified Gowin model {m} MHz 25.0 path_ns 40 cells_ns 30 routing_ns 11\n\
             Info: Unverified Gowin path {m} 4 636c6b\n\
             Info: Unverified Gowin step {m} clk-skew -1 61 43 62 43 636c6b\n\
             Info: Unverified Gowin step {m} clk-to-q 21 61 43 61 51 -\n\
             Info: Unverified Gowin step {m} routing 11 61 51 62 44 612062\n\
             Info: Unverified Gowin step {m} setup 9 62 44 62 44 -\n"
        )
            })
            .concat();
        let decode = |input: &str| parse("GW1NZ-1", "GW1NZ-ZV1FN32I2", input);
        let rows = decode(&log).unwrap();
        let path = rows[0].critical_path.as_ref().unwrap();
        assert_eq!(path.clock, "clk");
        assert_eq!(path.steps[2].net.as_deref(), Some("a b"));
        assert_eq!(path.steps[2].to, "b.D");
        assert_eq!(path.longest_step().unwrap().from, "a.C");
        for (valid, invalid) in [
            ("path 10 4", "path 10 3"),
            ("step 8", "step 9"),
            ("routing 11", "routing 12"),
            ("clk-skew -1", "clk-skew NaN"),
            ("612062", "610a62"),
            ("612062", "z!"),
            ("routing_ns 11", "routing_ns 12"),
            ("cells_ns 30", "cells_ns 31"),
        ] {
            assert!(decode(&log.replacen(valid, invalid, 1)).is_none());
        }
        assert!(decode(log.rsplit_once("Info:").unwrap().0).is_none());
    }

    #[test]
    fn only_exact_untimed_codes_have_grade_hypotheses() {
        let mut counts = [0; 3];
        for part in super::super::parts() {
            let models = if part.model == "GW1NZ-1" {
                ["8", "9", "10", "11"]
            } else {
                ["A6", "C7/I6", "C8/I7", "C9/I8"]
            };
            let log = models.map(|name| {
                format!("Info: Unverified Gowin model {name}  MHz 25.0  path_ns 40  cells_ns 30  routing_ns 10\n")
            }).concat();
            let rows = parse(part.model, part.code, &log);
            if !part.untimed() {
                assert!(rows.is_none());
                continue;
            }
            let rows = rows.unwrap();
            let leads = rows
                .iter()
                .filter_map(|row| Some((row.model.as_str(), row.hypothesis.as_deref()?)))
                .collect::<Vec<_>>();
            match part.speed {
                "I2" => {
                    counts[0] += 1;
                    assert_eq!(leads, [("10", "I2 typical")]);
                }
                "I3" => {
                    counts[1] += 1;
                    assert_eq!(leads, [("8", "I3 slow"), ("11", "I3 typical")]);
                }
                "ES" => {
                    counts[2] += 1;
                    assert_eq!(leads, [("C7/I6", "ES alias")]);
                }
                _ => panic!("unexpected untimed part"),
            }
        }
        assert_eq!(counts, [4, 4, 1]);
        let old = r#"{"model":"8","model_mhz":25.0,"path_ns":40,"cells_ns":30,"routing_ns":10}"#;
        assert!(serde_json::from_str::<GowinModel>(old)
            .unwrap()
            .hypothesis
            .is_none());
    }

    #[test]
    fn diagnostic_requires_four_distinct_models_for_this_die() {
        let log = ["8", "9", "10", "11"].map(|name| {
            format!("Info: Unverified Gowin model {name}  MHz 25.0  path_ns 40  cells_ns 30  routing_ns 10\n")
        }).concat();
        let rows = parse("GW1NZ-1", "GW1NZ-ZV1FN32I2", &log).unwrap();
        assert_eq!(rows.len(), 4);
        assert_eq!(rows[2].model_mhz, 25.0);
        assert!(parse("GW2A-18", "GW2A-LV18PG256EES", &log).is_none());
        assert!(parse("GW1NZ-1", "GW1NZ-ZV1FN32I2", &log.repeat(2)).is_none());
        assert!(parse("GW1NZ-1", "GW1NZ-ZV1FN32I2", log.lines().next().unwrap()).is_none());
        for invalid in ["NaN", "inf", "0", "-1"] {
            assert!(parse("GW1NZ-1", "GW1NZ-ZV1FN32I2", &log.replace("25.0", invalid)).is_none());
        }
        assert!(parse(
            "GW1NZ-1",
            "GW1NZ-ZV1FN32I2",
            &log.replace("model 9", "model 8")
        )
        .is_none());
    }
}
