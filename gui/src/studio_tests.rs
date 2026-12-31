// SPDX-License-Identifier: MPL-2.0
use super::*;
use std::time::SystemTime;

mod analyzer;
mod system;

#[test]
fn gowin_objectives_use_physical_placement() {
    use crate::core::Objective;
    let choices: Vec<_> = Objective::ALL.into_iter()
        .filter(|mode| mode.supported_on("gowin")).collect();
    assert_eq!(choices, [Objective::Performance, Objective::MinimumArea, Objective::FastBuild]);
    assert!(Objective::FastBuild.device_hint("gowin").contains("--area"));
    assert!(Objective::MinimumArea.device_hint("gowin").contains("--area"));
    assert!(!Objective::MinimumArea.supported_on("ice40"));
    assert!(Objective::ALL.iter().all(|mode| mode.supported_on("zynq7")));
}

#[test]
fn fast_build_is_limited_to_7_series_and_gowin() {
    use crate::core::Objective;
    assert_eq!(Objective::parse("fast-build"), Some(Objective::FastBuild));
    for flow in ["artix7", "spartan7", "kintex7", "zynq7"] {
        assert!(Objective::FastBuild.supported_on(flow));
        assert!(Objective::FastBuild.device_hint(flow).contains("shorter synthesis"));
    }
    assert!(Objective::FastBuild.supported_on("gowin"));
    for flow in ["ecp5", "ice40", "nexus", "machxo2"] {
        assert!(!Objective::FastBuild.supported_on(flow));
    }
}

#[test]
fn exact_device_picker_uses_only_supported_packages_and_speeds() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
    let rows = core::read_devices_checked(root).unwrap();
    for (model, pkg, count) in [
        ("XC7K355T", "FFG901", 4), ("XC7K410T", "FBV900", 4),
        ("XC7S15", "CPGA196", 4), ("XC7K325T", "FFG900", 4), ("XC7Z035", "FFG900", 3),
        ("GW1N-1P5C", "QFN48X", 4),
        ("GW1N-9C", "QFN60", 1), ("GW2A-18", "PBGA256E", 2), ("GW1NZ-1", "QFN32F", 5), ("XC7Z012S", "CLG485", 2),
    ] {
        let (dev, _) = engine::resolve_device(&rows, model).unwrap();
        let options = picker_parts(dev, pkg);
        assert_eq!(options.len(), count, "{model} {pkg}");
        for code in options {
            let (row, rest) = engine::resolve_device(&rows, &code).unwrap();
            assert_eq!(dev.device,row.device);
            assert_eq!(engine::resolve_part(row, &rest, &code, pkg, "", None).unwrap().package, pkg);
        }
    }
    let (dev, _) = engine::resolve_device(&rows, "GW1NR-9C").unwrap();
    assert!(FamilyFilter::Gowin.matches(&dev.flow));
    assert!(picker_match(dev, "gw1nr-lv9qn88pc6/i5", None, false));
}

#[test]
fn exact_catalog_queries_keep_the_revision_package_and_grade() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
    let rows = core::read_devices_checked(root).unwrap();
    let mut counts = [0; 3];
    for p in engine::gowin::parts() {
        let code = format!("{}:{}", p.model, p.code);
        let (d, suffix) = engine::resolve_device(&rows, &code.to_ascii_lowercase()).unwrap();
        for name in [&code[..], p.code] {
            let resolved = engine::resolve_device(&rows, name).ok();
            let item = picker_target(d, name, resolved.as_ref().map(|(row, s)| (*row, s.as_str())))
                .unwrap().unwrap();
            assert_eq!((&item.code[..], &item.package[..], &item.speed[..]), (&code[..], p.package, p.speed));
            assert_eq!(item.buildable, p.supported());
            assert_eq!(item.untimed, p.untimed());
            assert_eq!(picker_untimed(&item.code), p.untimed());
        }
        assert_eq!(engine::resolve_part(d, &suffix, &code, "", "", None).is_ok(), p.supported());
        let pins = engine::catalog_pins(d, p.package).unwrap();
        assert!(pins.starts_with("pin\tbank\tsite\tfunctions\treserved\n"));
        assert_eq!(pins.lines().count(), engine::gowin::pins(p.model, p.package).len() + 1);
        assert!(p.supported());
        let options = picker_parts(d, p.package);
        assert!(options.contains(&code));
        assert!(!picker_untimed(&options[0]));
        if p.untimed() {
            let default = engine::resolve_part(d, "", p.model, p.package, "", None).unwrap();
            assert!(!engine::gowin::untimed(p.model, &default.part));
            let exact = engine::resolve_part(d, "", p.model, p.package, p.speed, None).unwrap();
            assert_eq!(exact.part, p.code);
        }
        counts[usize::from(p.untimed())] += 1;
    }
    for d in rows.iter().filter(|d| core::is_series7(&d.flow)) {
        for pkg in &d.packages {
            for code in picker_parts(d, pkg) {
                let (row, suffix) = engine::resolve_device(&rows, &code).unwrap();
                let item = picker_target(d, &code, Some((row, &suffix))).unwrap().unwrap();
                assert!(item.buildable);
                assert_eq!(item.code, code);
                assert_eq!(&item.package, pkg);
                let pins = engine::catalog_pins(d, pkg).unwrap();
                assert!(pins.starts_with("pin\tbank\n") && pins.lines().count() > 1);
                counts[2] += 1;
            }
        }
    }
    assert_eq!(counts, [451, 9, 728]);
    for bad in ["XC7A12TCPG238-9", "GW1NZ-1:GW1NZ-ZV1FN32I9"] {
        let (d, suffix) = engine::resolve_device(&rows, bad).unwrap();
        assert!(picker_target(d, bad, Some((d, &suffix))).is_err());
    }
}

#[test]
fn artix_device_search_includes_all_eight_models() {
    let devices = core::parse_device_table(include_str!("../../lib/artix7.tsv")).unwrap();
    let (row, _) = engine::resolve_device(&devices, "XC7A25T-1CPG238C").unwrap();
    assert_eq!(row.build, "yes");
    assert!(FamilyFilter::Artix7.matches(&row.flow));
    assert!(row.packages.iter().any(|pkg| pkg == "CPG238"));
    assert!(picker_match(row, "", None, false));
    assert!(picker_match(row, "xc7a25t-1cpg238c", Some(&row.device), false));
    assert!(picker_match(row, "cpg238", None, true));
    assert_eq!(devices.iter().filter(|d| picker_match(d, "", None, false)).count(), 8);
}

#[test]
fn all_artix_package_maps_have_unique_io_pins_and_numeric_banks() {
    let devices = core::parse_device_table(include_str!("../../lib/artix7.tsv")).unwrap();
    let mut totals = (0, 0);
    for device in devices {
        for pkg in &device.packages {
            let mut seen = std::collections::HashSet::new();
            for (bank, pins) in core::artix_io_banks(&device.device, pkg) {
                assert!(bank.parse::<u16>().is_ok());
                for pin in pins.split(',') {
                    assert!(!pin.is_empty() && seen.insert(pin));
                }
            }
            assert!(!seen.is_empty());
            totals.0 += 1;
            totals.1 += seen.len();
        }
    }
    assert_eq!(totals, (35, 8052));
    let banks = core::artix_io_banks("xc7a12t", "cpg238");
    assert!(banks.iter().any(|(b, pins)| *b == "15" && pins.split(',').any(|pin| pin == "A14")));
    assert!(core::artix_io_banks("XC7A12T", "CPG236").is_empty());
}

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        let stamp = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("studio_test_{}_{stamp}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn file(&self, name: &str) -> PathBuf {
        let path = self.0.join(name);
        fs::write(&path, name).unwrap();
        path
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn installed_app_can_copy_one_project_per_family_without_overwrite() {
    let scratch = Scratch::new();
    let examples = start::examples(&scratch.0);
    let mut devices = core::parse_device_table(include_str!("../../lib/devices.tsv")).unwrap();
    devices.extend(core::parse_device_table(include_str!("../../lib/artix7.tsv")).unwrap());
    // OpenXC7 is a separately installed kit, outside the built-in Lattice database packs.
    assert_eq!(examples.len(), chipdb::Family::ALL.len() + 1);
    for family in chipdb::Family::ALL {
        assert!(examples.iter().any(|e| chipdb::Family::from_flow(&e.info.family) == Some(family)));
    }
    assert!(examples.iter().any(|e| e.info.family == "artix7"));
    for sample in &examples {
        let (device, suffix) = engine::resolve_device(&devices, &sample.info.device).unwrap();
        let part = engine::resolve_part(device, &suffix, &sample.info.device, &sample.info.package, "", None).unwrap();
        assert_eq!(part.package, sample.info.package);
        let dir = sample.create(&scratch.0).unwrap();
        let cfg = core::parse_cfg(&dir.join("design.cfg"));
        assert!(dir.join(&cfg["SRCS"]).is_file());
        assert!(workspace::find_constraints_file(&dir).is_some());
        let source = dir.join(&cfg["SRCS"]);
        fs::write(&source, "edited").unwrap();
        let next = sample.create(&scratch.0).unwrap();
        assert_ne!(dir, next);
        assert_eq!(fs::read_to_string(source).unwrap(), "edited");
    }
}

#[test]
fn generated_stimulus_receives_rtl_and_data() {
    let dir = Scratch::new();
    let paths = ["latest.sv", "pins.pcf", "memory.hex", "defs.svh", "design.cfg"].map(|name| dir.file(name));
    let (files, tb) = simulation_inputs(&paths, None, SimMode::Rtl).unwrap();
    assert_eq!(
        files.iter().map(|(n, _)| n.as_str()).collect::<Vec<_>>(),
        ["latest.sv", "memory.hex", "defs.svh"]
    );
    assert!(tb.is_none());
}

#[test]
fn selected_testbench_is_compiled_once() {
    let dir = Scratch::new();
    let paths = ["core.v", "tb_core.v", "core_test.sv", "stim.sv"].map(|name| dir.file(name));
    let (files, tb) = simulation_inputs(&paths, Some(&paths[3]), SimMode::Rtl).unwrap();
    assert_eq!(tb.as_ref(), Some(&paths[3]));
    assert_eq!(files, [("core.v".to_owned(), "core.v".to_owned())]);
    let paths = ["core.vhd", "tb_first.vhd", "tb_second.vhdl"].map(|name| dir.file(name));
    let (files, tb) = simulation_inputs(&paths, Some(&paths[2]), SimMode::Vhdl).unwrap();
    assert_eq!(
        files.iter().map(|(n, _)| n.as_str()).collect::<Vec<_>>(),
        ["core.vhd", "tb_second.vhdl"]
    );
    assert!(tb.is_none());
    assert!(simulation_inputs(&paths, Some(&dir.0.join("missing.vhd")), SimMode::Vhdl).is_err());
}

#[test]
fn empty_diagnostics_do_not_imply_a_successful_lint() {
    assert!(!core::LintReport::finish(vec![], vec![], true).passed);
    assert!(!core::LintReport::finish(vec![], vec!["GHDL unavailable".into()], false).passed);
    assert!(core::LintReport::finish(vec![], vec!["Verilog OK".into()], true).passed);
}

#[test]
fn interactive_save_reports_blocked_tabs_and_preserves_edits() {
    let mut ed = CodeEditor::default();
    ed.new_tab("top.v", "module top; endmodule", editor::Lang::Verilog);
    ed.tabs[ed.active].read_only = true;
    assert!(ed.save_all_interactive().is_err());
    assert!(ed.any_dirty());
    assert!(ed.take_saved_paths().is_empty());
}

#[test]
fn build_feedback_distinguishes_timing_and_check_failures() {
    let mut r = BuildReport {
        build_ok: true,
        timing_state: "missed".into(),
        check_state: "pass".into(),
        formal_state: "pass".into(),
        fmax: 84.88,
        target_mhz: 100.0,
        ..Default::default()
    };
    assert_eq!(report::result_status(&r), (Status::Fail, "Timing missed"));
    assert!(report::completion_message(&r).contains("84.88 MHz < 100.00 MHz"));
    r.formal_state = "fail".into();
    assert_eq!(report::result_status(&r), (Status::Fail, "Failed"));
    let details = report::completion_message(&r);
    assert!(details.contains("clock target missed") && details.contains("formal check failed"));
    r.timing_state = "met".into();
    assert_eq!(report::result_status(&r), (Status::Fail, "Proof failed"));
    r.formal_state = "unproven".into();
    assert_eq!(report::result_status(&r).0, Status::Warn);
    assert!(report::completion_message(&r).contains("inconclusive"));
    r.check_state = "fail".into();
    assert_eq!(report::result_status(&r), (Status::Fail, "Simulation failed"));
    r.build_ok = false;
    assert_eq!(report::result_status(&r), (Status::Fail, "Build failed"));
}

#[test]
fn build_panel_links_to_missed_timing_and_omits_missing_frequency() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.last_report = Some(BuildReport {
        build_ok: true,
        timing_state: "missed".into(),
        check_state: "pass".into(),
        formal_state: "pass".into(),
        fmax: 84.88,
        target_mhz: 100.0,
        ..Default::default()
    });
    let draw = |app: &mut StudioApp, events| {
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(260.0, 880.0))),
            events,
            ..Default::default()
        };
        ctx.run(input, |ctx| {
            egui::CentralPanel::default().frame(theme::panel_frame()).show(ctx, |ui| app.flow_panel(ui, ctx));
        }).shapes.into_iter().filter_map(|s| match s.shape {
            egui::Shape::Text(t) => Some((t.galley.text().to_owned(), t.visual_bounding_rect())),
            _ => None,
        }).collect::<Vec<_>>()
    };
    draw(&mut app, vec![]);
    let labels = draw(&mut app, vec![]);
    let rect = |label: &str| labels.iter().find(|(s, _)| s.contains(label)).unwrap_or_else(|| panic!("missing {label}")).1;
    let badge = rect("Timing missed");
    assert!(badge.right() < 260.0 && badge.left() > rect("Results").right());
    let pos = rect("Inspect timing").center();
    let click = |pressed| egui::Event::PointerButton {
        pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
    };
    app.analysis.sub_tab = Some(analysis::AnalysisSubTab::Schematic);
    draw(&mut app, vec![egui::Event::PointerMoved(pos), click(true)]);
    draw(&mut app, vec![click(false)]);
    assert_eq!(app.page, Page::Timing);
    assert_eq!(app.analysis.sub_tab, Some(analysis::AnalysisSubTab::Timing));
    let r = app.last_report.as_mut().unwrap();
    r.timing_state = "no clock".into();
    r.fmax = 0.0;
    assert_eq!(report::completion_message(r), "Build verified");
    let labels = draw(&mut app, vec![]);
    assert!(labels.iter().any(|(t, _)| t == "No clocked path"));
    assert!(!labels.iter().any(|(t, _)| t.contains("Inspect timing") || t == "0.00"));
}

#[test]
fn report_timing_link_returns_from_netlist_to_the_top_once() {
    use crate::analysis::AnalysisSubTab;
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.last_report = Some(BuildReport {
        out_dir: scratch.0.clone(),
        fmax: 123.0,
        target_mhz: 100.0,
        timing_state: "met".into(),
        timing_source: "icetime".into(),
        ..Default::default()
    });
    let mut frame = 0;
    let mut timing_visible = |app: &mut StudioApp, scroll: bool| {
        frame += 1;
        let mut input = egui::RawInput {
            time: Some(frame as f64 / 30.0),
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(830.0, 265.0))),
            ..Default::default()
        };
        if scroll {
            input.events.push(egui::Event::PointerMoved(egui::pos2(300.0, 185.0)));
            input.events.push(egui::Event::MouseWheel {
                unit: egui::MouseWheelUnit::Point,
                delta: Vec2::new(0.0, -180.0),
                modifiers: egui::Modifiers::NONE,
            });
        }
        let out = ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| app.page_timing(ui, ctx));
        });
        out.shapes.iter().any(|s| matches!(&s.shape, egui::Shape::Text(t)
            if t.galley.text() == "Final timing from icetime" && s.clip_rect.contains(t.pos)))
    };
    for tab in [AnalysisSubTab::Timing, AnalysisSubTab::Schematic] {
        app.analysis.sub_tab = Some(tab);
        app.show_timing_summary();
        assert_eq!(app.analysis.sub_tab, Some(AnalysisSubTab::Timing));
        assert!(timing_visible(&mut app, false));
        timing_visible(&mut app, true);
        // Let the scroll animation settle and make sure the next frames keep the new position.
        for _ in 0..30 {
            timing_visible(&mut app, false);
        }
        assert!(!timing_visible(&mut app, false));
    }
}

#[test]
fn report_copy_buttons_use_the_current_build_directory_and_whole_checksum() {
    let ctx = egui::Context::default();
    let app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let report = BuildReport {
        out_dir: PathBuf::from("work/my build"),
        artifacts: vec![core::ArtifactInfo { name: "design.bin".into(), size: 28_000 }],
        sha256: "123456789abcdef0".repeat(4),
        ..Default::default()
    };
    let draw = |width, events| {
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(width, 1800.0))),
            events,
            ..Default::default()
        };
        ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| {
                report::summary(ui, &app, &report);
            });
        })
    };
    for width in [1700.0, 800.0] {
        for _ in 0..3 {
            draw(width, vec![]);
        }
        let buttons: Vec<_> = draw(width, vec![]).shapes.into_iter().filter_map(|s| match s.shape {
            egui::Shape::Text(t) if t.galley.text() == icon::COPY => Some(t.visual_bounding_rect().center()),
            _ => None,
        }).collect();
        assert_eq!(buttons.len(), 2);
        let path = report.out_dir.join("design.bin").display().to_string();
        for (pos, expected) in buttons.into_iter().zip([path, report.sha256.clone()]) {
            let click = |pressed| egui::Event::PointerButton {
                pos,
                button: egui::PointerButton::Primary,
                pressed,
                modifiers: egui::Modifiers::NONE,
            };
            draw(width, vec![egui::Event::PointerMoved(pos), click(true)]);
            let result = draw(width, vec![click(false)]);
            assert_eq!(result.platform_output.copied_text, expected);
        }
    }
}

#[test]
fn verification_logs_open_on_demand_and_stay_with_their_build() {
    let ctx = egui::Context::default();
    let app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let first = Scratch::new();
    let second = Scratch::new();
    let mut report = BuildReport {
        out_dir: first.0.clone(),
        build_ok: true,
        timing_state: "met".into(),
        check_state: "pass".into(),
        formal_state: "not run".into(),
        formal_line: "Formal: equivalence unverified. Yosys could not compare the remaining memories or processes.".into(),
        notes: vec!["The formal model still contains memories or processes. See formal.log for the affected netlist.".into()],
        ..Default::default()
    };
    let draw = |r: &BuildReport, width, events| {
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(width, 1800.0))),
            events,
            ..Default::default()
        };
        ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| {
                report::summary(ui, &app, r);
            });
        })
    };
    let shapes = |r: &BuildReport, width| {
        for _ in 0..3 { draw(r, width, vec![]); }
        draw(r, width, vec![]).shapes.into_iter().filter_map(|s| match s.shape {
            egui::Shape::Text(t) if !t.galley.text().is_empty() => Some((t.galley.text().to_owned(), t.visual_bounding_rect())),
            _ => None,
        }).collect::<Vec<_>>()
    };
    let click = |r: &BuildReport, width, label: &str| {
        let labels = shapes(r, width);
        let pos = labels.iter().find(|(text, _)| text.contains(label)).unwrap().1.center();
        let button = |pressed| egui::Event::PointerButton {
            pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
        };
        draw(r, width, vec![egui::Event::PointerMoved(pos), button(true)]);
        draw(r, width, vec![button(false)]).platform_output.copied_text
    };
    fs::write(first.file("check.log"), "successful simulation").unwrap();
    let path = first.file("formal.log");
    for width in [590.0, 1750.0] {
        assert!(!shapes(&report, width).iter().any(|(t, _)| t.contains("Copy excerpt")));
        fs::write(&path, format!("Discarded prefix {}\nERROR: Gold module contains memories or processes.", "a".repeat(5100))).unwrap();
        click(&report, width, "View verification logs");
        fs::write(&path, "later contents").unwrap();
        let copy = click(&report, width, "Copy excerpt");
        assert!(copy.contains("formal.log") && copy.contains("last 4 KiB") && copy.contains("ERROR: Gold"));
        assert!(!copy.contains("Discarded prefix") && !copy.contains("successful simulation"));
        for (text, rect) in shapes(&report, width) {
            assert!(rect.left() >= 0.0 && rect.right() <= width, "{width} {text} {rect:?}");
        }
        click(&report, width, "Hide verification logs");
    }
    click(&report, 800.0, "View verification logs");
    report.out_dir = second.0.clone();
    assert!(!shapes(&report, 800.0).iter().any(|(t, _)| t.contains("later contents")));
    click(&report, 800.0, "View verification logs");
    assert!(shapes(&report, 800.0).iter().any(|(t, _)| t.contains("No verification logs")));
    report.formal_state = "pass".into();
    assert!(!shapes(&report, 800.0).iter().any(|(t, _)| t.contains("verification logs")));
}

#[test]
fn report_matches_percentage_to_the_logic_row() {
    use crate::core::UtilItem;
    let mut r = BuildReport {
        utilization: vec![
            UtilItem { name: "TRELLIS_IO".into(), used: 32, total: 64, pct: 50 },
            UtilItem { name: "TRELLIS_COMB".into(), used: 32, total: 800, pct: 4 },
        ],
        ..Default::default()
    };
    let res = workspace::summarize_resources(&r);
    assert_eq!((res.luts, res.logic_total, res.logic_pct), (32, 800, 4));
    r.utilization.pop();
    assert_eq!(workspace::summarize_resources(&r).logic_total, 0);
}

#[test]
fn report_reflows_files_and_metrics_without_clipping() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let hash = "abcd0123".repeat(8);
    let mut report = BuildReport {
        device: "iCE40HX1K".into(),
        package: "tq144".into(),
        build_ok: true,
        timing_state: "no clock".into(),
        check_state: "pass".into(),
        formal_state: "unproven".into(),
        check_line: "Simulation: 2000 cycles, 0 mismatches".into(),
        formal_line: "Register transitions could not be proven for every possible input and starting state.".into(),
        sha256: hash.clone(),
        ..Default::default()
    };
    for name in ["design.bin", "design.asc", "synth.json", "post_pnr.json", "post_pnr.v"] {
        report.artifacts.push(core::ArtifactInfo { name: name.into(), size: 2_900_000 });
    }
    app.last_report = Some(report);
    for width in [1750.0, 1130.0, 960.0, 740.0, 590.0, 1520.0] {
        let mut labels = std::collections::HashMap::new();
        for _ in 0..3 {
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(width, 2200.0))),
                ..Default::default()
            };
            let output = ctx.run(input, |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| app.report_summary(ui));
            });
            labels.clear();
            for shape in output.shapes {
                if let egui::Shape::Text(text) = shape.shape {
                    labels.insert(text.galley.text().to_owned(), text.visual_bounding_rect());
                }
            }
        }
        for (label, rect) in &labels {
            assert!(rect.left() >= 0.0 && rect.right() <= width, "{width} {label} {rect:?}");
        }
        assert!(labels.contains_key(&hash));
        assert!(labels.contains_key("No clocked path"));
        assert!(!labels.keys().any(|t| t.contains("0.00 MHz achieved")));
        let files = labels["Output files"];
        let checks = labels["Verification"];
        let chart = labels["Place-and-route seeds"];
        if width >= 1520.0 {
            assert!(files.left() > chart.right());
            assert!((files.top() - checks.top()).abs() < 5.0);
        } else {
            assert!(files.top() > chart.bottom());
        }
        let resources = labels["Resource utilization"];
        assert_eq!(chart.top() > resources.bottom(), width < 900.0, "resource placement at {width}");
        assert_eq!(labels["Logic used"].top() > labels["Result"].bottom(), width < 1000.0, "metric placement at {width}");
    }
}

#[test]
fn report_uses_completed_trial_count_and_respects_manual_budgets() {
    assert!(matches!(Effort::next_search("ice40", 4, 0), Some((Effort::Default, "Normal", 8))));
    assert!(matches!(Effort::next_search("ice40", 8, 0), Some((Effort::High, "High", 16))));
    for flow in ["ecp5", "nexus", "machxo2"] {
        assert!(matches!(Effort::next_search(flow, 2, 0), Some((Effort::Default, "Normal", 4))));
        assert!(matches!(Effort::next_search(flow, 4, 0), Some((Effort::High, "High", 8))));
        assert!(Effort::next_search(flow, 8, 0).is_none());
        assert!(Effort::next_search(flow, 2, 2).is_none());
        assert!(Effort::next_search(flow, 0, 0).is_none());
    }
}

#[test]
fn live_steps_keep_the_clock_verdict_and_wait_for_simulation() {
    use crate::core::BuildProgress;
    let view = |build: &widgets::LiveBuild, stage: &str| {
        let mut steps = widgets::flow_steps(true, stage, None, None);
        build.apply(&mut steps, stage);
        assert!(steps.iter().all(|s| s.action == widgets::StepAction::Output));
        steps
    };
    let mut build = widgets::LiveBuild::new(true, true);
    build.update(BuildProgress::Seeds { finished: 3, total: 8 });
    assert_eq!(view(&build, "pnr")[1].detail, "3 of 8 seeds finished");
    build.update(BuildProgress::Checking { simulation: true, formal: true });
    let packing = view(&build, "pack");
    assert_eq!(packing[1].status, Status::Pass);
    for index in [2, 4, 5] {
        assert_eq!(packing[index].status, Status::Running);
    }
    assert_ne!(view(&build, "check")[3].status, Status::Pass);
    build.update(BuildProgress::Timing { state: "missed".into(), mhz: 85.0, target: 100.0 });
    build.update(BuildProgress::ProofReady);
    let checking = view(&build, "check");
    assert_eq!(checking[3].status, Status::Fail);
    assert_eq!(checking[3].detail, "85.00 MHz < 100.00 MHz");
    assert_eq!(checking[4].status, Status::Running);
    assert_eq!(checking[5].status, Status::Pending);
    build.update(BuildProgress::Simulation { state: "fail".into(), line: "Simulation: mismatch".into() });
    let proving = view(&build, "formal");
    assert_eq!(proving[3].status, Status::Fail);
    assert_eq!(proving[4].status, Status::Fail);
    assert_eq!(proving[4].detail, "mismatch");
    assert_eq!(proving[5].status, Status::Running);
    let disabled = view(&widgets::LiveBuild::new(false, true), "pnr");
    assert!(disabled[4..].iter().all(|s| s.status == Status::Skipped));
    assert_eq!(disabled[3].status, Status::Pending);
}

#[test]
fn failed_build_reports_the_actual_stage() {
    let report = BuildReport::default();
    for (index, stage) in ["synth", "pnr", "pack"].iter().enumerate() {
        let steps = widgets::flow_steps(false, "", Some(stage), Some(&report));
        assert_eq!(steps[index].status, Status::Fail);
        assert!(steps[index + 1..].iter().all(|step| step.status == Status::Pending));
    }
}

#[test]
fn clearing_search_keeps_focus_and_does_not_move_the_next_control() {
    let ctx = egui::Context::default();
    let _app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let draw = |query: &mut String, events| {
        let mut edge = 0.0;
        let mut changed = false;
        let mut focused = false;
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(480.0, 120.0))),
            events,
            ..Default::default()
        };
        let output = ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| {
                ui.horizontal(|ui| {
                    let r = theme::search_field(ui, query, "Find", 150.0);
                    changed = r.changed();
                    focused = r.has_focus();
                    edge = ui.label("Next").rect.left();
                });
            });
        });
        (output, edge, changed, focused)
    };
    let mut query = String::new();
    let (_, empty, _, _) = draw(&mut query, vec![]);
    query.push_str("clock");
    let (output, filled, _, _) = draw(&mut query, vec![]);
    assert!((empty - filled).abs() <= 1.0, "{empty} vs {filled}");
    let pos = output.shapes.into_iter().find_map(|s| match s.shape {
        egui::Shape::Text(t) if t.galley.text() == icon::X => Some(t.visual_bounding_rect().center()),
        _ => None,
    }).unwrap();
    let click = |pressed| egui::Event::PointerButton {
        pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
    };
    draw(&mut query, vec![egui::Event::PointerMoved(pos), click(true)]);
    let (_, _, changed, focused) = draw(&mut query, vec![click(false)]);
    assert!(changed && focused && query.is_empty());
    draw(&mut query, vec![egui::Event::Text("next".into())]);
    assert_eq!(query, "next");
}

#[test]
fn quick_open_filters_and_wraps_to_a_file_outside_the_viewport() {
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let mut files: Vec<_> = (0..4999).map(|i| scratch.0.join(format!("block_{i:04}.sv"))).collect();
    let last = scratch.file("block_4999.sv");
    files.push(last.clone());
    app.project = Some(Project {
        dir: scratch.0.clone(),
        name: "demo".into(),
        explorer: explorer::FileList::new(&files),
        files,
    });
    app.commands.show();
    let mut frame = 0;
    let mut draw = |events: Vec<egui::Event>| {
        frame += 1;
        let input = egui::RawInput {
            time: Some(frame as f64 / 30.0),
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1100.0, 700.0))),
            events,
            ..Default::default()
        };
        let output = ctx.run(input, |ctx| app.command_dialog(ctx));
        output
            .shapes
            .into_iter()
            .filter_map(|shape| {
                if let egui::Shape::Text(text) = shape.shape {
                    let name = text.galley.text();
                    if name.starts_with("block_") && shape.clip_rect.contains(text.pos) {
                        return Some(name.to_owned());
                    }
                }
                None
            })
            .collect::<Vec<_>>()
    };
    let key = |key| egui::Event::Key {
        key,
        physical_key: None,
        pressed: true,
        repeat: false,
        modifiers: egui::Modifiers::NONE,
    };
    for _ in 0..3 {
        draw(vec![]);
    }
    draw(vec![egui::Event::Text("BLOCK_".into())]);
    let first = draw(vec![]);
    assert_eq!(first.first().map(String::as_str), Some("block_0000.sv"));
    assert!(first.len() < 20);
    draw(vec![key(egui::Key::ArrowUp)]);
    for _ in 0..20 {
        draw(vec![]);
    }
    let end = draw(vec![]);
    assert_eq!(end.last().map(String::as_str), Some("block_4999.sv"));
    draw(vec![key(egui::Key::Enter)]);
    assert_eq!(app.editor.active_path(), Some(last));
    assert!(!app.commands.open);
}

#[test]
fn collapsing_build_settings_gives_space_to_files_and_keeps_the_options() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let files = (0..50).map(|i| PathBuf::from(format!("unit_{i:02}.sv"))).collect::<Vec<_>>();
    app.project = Some(Project {
        name: "project".into(), dir: PathBuf::new(), explorer: explorer::FileList::new(&files), files,
    });
    app.auto_pins = true;
    app.seeds = 4;
    let draw = |app: &mut StudioApp, events| {
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(250.0, 625.0))),
            events, ..Default::default()
        };
        ctx.run(input, |ctx| {
            egui::CentralPanel::default().frame(theme::panel_frame()).show(ctx, |ui| app.explorer(ui));
        }).shapes.into_iter().filter_map(|s| match s.shape {
            egui::Shape::Text(t) => Some((t.galley.text().to_owned(), t.visual_bounding_rect())),
            _ => None,
        }).collect::<Vec<_>>()
    };
    let toggle = |app: &mut StudioApp, collapsed: bool| {
        draw(app, vec![]);
        let labels = draw(app, vec![]);
        let (label, rect) = labels.iter().find(|(s, _)| s.contains("Build settings")).unwrap();
        assert_eq!(label.contains("Trial pins"), collapsed);
        assert!(rect.bottom() < 625.0 && rect.right() < 250.0);
        assert_eq!(labels.iter().any(|(s, _)| s == "Objective"), !collapsed);
        assert_eq!(labels.iter().any(|(s, _)| s == "Effort"), !collapsed);
        let pos = rect.center();
        for pressed in [true, false] {
            draw(app, vec![egui::Event::PointerMoved(pos), egui::Event::PointerButton {
                pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE,
            }]);
        }
        labels.iter().filter(|(s, _)| s.starts_with("unit_")).count()
    };
    let initial = toggle(&mut app, false);
    assert!(toggle(&mut app, true) > initial);
    assert_eq!(toggle(&mut app, false), initial);
    assert!(app.auto_pins);
    assert_eq!(app.seeds, 4);
}

#[test]
fn tabs_accept_clicks_on_the_padded_edge_of_the_label() {
    let ctx = egui::Context::default();
    theme::install_fonts(&ctx);
    let mut tab = ConsoleTab::Output;
    let mut draw = |events: Vec<egui::Event>| {
        let mut changed = false;
        let output = ctx.run(egui::RawInput { events, ..Default::default() }, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| {
                changed = theme::tabs(ui, &mut tab, &[
                    (ConsoleTab::Output, "Output"), (ConsoleTab::Problems, "Problems")
                ]);
            });
        });
        let target = output.shapes.iter().find_map(|shape| match &shape.shape {
            egui::Shape::Text(text) if text.galley.text() == "Problems" =>
                Some(text.pos + Vec2::new(-3.0, 6.0)),
            _ => None,
        }).expect("visible Problems tab");
        (target, changed)
    };
    let (pos, _) = draw(vec![]);
    let button = |pressed| egui::Event::PointerButton {
        pos, pressed, button: egui::PointerButton::Primary, modifiers: egui::Modifiers::NONE,
    };
    draw(vec![egui::Event::PointerMoved(pos), button(true)]);
    assert!(draw(vec![button(false)]).1);
    assert!(tab == ConsoleTab::Problems);
}

/// A slow frame can hold the whole key stroke. Ctrl is up again at its end, so only the key event knows it was down.
#[test]
fn a_short_ctrl_stroke_within_one_frame_counts() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.project = Some(Project {
        dir: PathBuf::new(), name: "demo".into(), explorer: explorer::FileList::new(&[]), files: Vec::new(),
    });
    app.page = Page::Editor;
    let ctrl = egui::Modifiers { ctrl: true, command: true, ..Default::default() };
    let stroke = |app: &mut StudioApp, key, modifiers| {
        let event = |pressed| egui::Event::Key { key, physical_key: None, pressed, repeat: false, modifiers };
        let input = egui::RawInput { events: vec![event(true), event(false)], ..Default::default() };
        let _ = ctx.run(input, |ctx| app.handle_shortcuts(ctx));
    };
    let before = app.console_visible();
    stroke(&mut app, egui::Key::J, ctrl);
    assert_ne!(app.console_visible(), before);
    stroke(&mut app, egui::Key::J, egui::Modifiers::NONE);
    assert_ne!(app.console_visible(), before, "the plain letter is not a shortcut");
    stroke(&mut app, egui::Key::Comma, ctrl);
    assert!(app.show_settings);
    stroke(&mut app, egui::Key::F, egui::Modifiers { shift: true, ..ctrl });
    assert!(!app.search.open, "the editor handles this one");
    app.page = Page::Reports;
    stroke(&mut app, egui::Key::F, ctrl);
    assert!(!app.search.open);
    stroke(&mut app, egui::Key::F, egui::Modifiers { shift: true, ..ctrl });
    assert!(app.search.open);
    stroke(&mut app, egui::Key::K, ctrl);
    assert!(app.commands.open);
}

#[test]
fn another_chip_does_not_keep_the_part_number_of_the_old_one() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let scratch = Scratch::new();
    let old = "# filter\nTOP=fir\nFREQ=40\nCLK=clk\nFAMILY=ecp5\nDEVICE=25k\nPACKAGE=CABGA256\nSPEED=6\n\
        FLOW_PART=LFE5U-25F\nDIA_PART=LFE5U-25F-6BG256C\n";
    let cfg = scratch.0.join("design.cfg");
    fs::write(&cfg, old).unwrap();
    app.project = Some(Project {
        name: "fir".into(), dir: scratch.0.clone(), explorer: explorer::FileList::new(&[]), files: Vec::new(),
    });
    app.load_target(&scratch.0);
    let keys = || core::parse_cfg(&cfg);
    // Another clock, or the full name of the same chip, is no new target.
    app.freq_mhz = 50.0;
    assert!(app.save_project_cfg());
    assert_eq!(keys()["DEVICE"], "LFE5U-25F");
    assert_eq!(keys()["DIA_PART"], "LFE5U-25F-6BG256C");
    assert_eq!(keys()["SPEED"], "6");
    app.set_device("LFE5U-45F", "CABGA256");
    let text = fs::read_to_string(&cfg).unwrap();
    assert!(!text.contains("LFE5U-25F") && !text.contains("_PART"), "{text}");
    assert_eq!((keys()["FAMILY"].as_str(), keys()["SPEED"].as_str()), ("ecp5", "6"));
    assert!(text.contains("# filter") && text.contains("CLK=clk"));
    // The command line refuses a FAMILY that does not fit the DEVICE.
    app.set_device("LIFCL-40", "CABGA400");
    assert_eq!(keys()["FAMILY"], "nexus");
    assert!(!keys().contains_key("SPEED"), "a grade of the ECP5");
    app.set_device("iCE40HX8K", "ct256");
    assert_eq!(keys()["FAMILY"], "ice40");
}

#[test]
fn a_new_target_replaces_the_synthesis_family_and_the_icecube_part() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let scratch = Scratch::new();
    let cfg = scratch.0.join("design.cfg");
    app.project = Some(Project {
        name: "t".into(), dir: scratch.0.clone(), explorer: explorer::FileList::new(&[]), files: Vec::new(),
    });
    fs::write(&cfg, "TOP=t\nFREQ=12\nFAMILY=machxo2\nYFAM=xo2\nDEVICE=LCMXO2-1200\nPACKAGE=TQFP144\n").unwrap();
    app.load_target(&scratch.0);
    app.set_device("LCMXO3LF-6900C", "CABGA256");
    assert_eq!(core::parse_cfg(&cfg)["YFAM"], "xo3");
    app.set_device("iCE40UP5K", "sg48");
    assert!(!core::parse_cfg(&cfg).contains_key("YFAM"));
    fs::write(&cfg, "TOP=t\nFREQ=12\nDEVICE=up5k\nPACKAGE=sg48\nICE_PART=iCE40UP5K\nICE_DEV=5K\n").unwrap();
    app.load_target(&scratch.0);
    app.set_device("iCE40HX1K", "tq144");
    assert!(!fs::read_to_string(&cfg).unwrap().contains("ICE_"));
}

#[test]
fn the_program_page_says_whether_the_bitstream_is_verified() {
    let ctx = egui::Context::default();
    theme::install_fonts(&ctx);
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let scratch = Scratch::new();
    let report = BuildReport {
        out_dir: scratch.0.clone(), build_ok: true, bitstream: Some(scratch.file("design.bin")),
        timing_state: "met".into(), check_state: "pass".into(), formal_state: "pass".into(), ..Default::default()
    };
    let mut labels = |report: Option<BuildReport>| {
        app.last_report = report;
        let mut draw = || ctx.run(egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1200.0, 900.0))), ..Default::default()
        }, |ctx| { egui::CentralPanel::default().show(ctx, |ui| app.page_program(ui, ctx)); });
        draw();
        draw().shapes.into_iter().filter_map(|s| match s.shape {
            egui::Shape::Text(t) => Some(t.galley.text().to_owned()),
            _ => None,
        }).collect::<Vec<_>>()
    };
    let has = |labels: &[String], text: &str| labels.iter().any(|t| t == text);
    assert!(has(&labels(Some(report.clone())), "Verified"));
    let unchecked = BuildReport { formal_state: "not run".into(), ..report.clone() };
    let shown = labels(Some(unchecked));
    assert!(has(&shown, "Not fully verified") && !has(&shown, "Verified"), "{shown:?}");
    assert!(shown.iter().any(|t| t.contains("formal check not run")), "{shown:?}");
    assert!(has(&labels(Some(BuildReport { timing_state: "missed".into(), ..report })), "Timing missed"));
    let empty = labels(None);
    assert!(!has(&empty, "Verified") && !has(&empty, "Not fully verified"));
}

#[test]
fn focus_hides_output_and_restores_it_without_losing_build_messages() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.project = Some(Project {
        dir: PathBuf::new(),
        name: "demo".into(),
        explorer: explorer::FileList::new(&[]),
        files: Vec::new(),
    });
    app.page = Page::Editor;
    app.reveal_console();
    app.out_log.push("Previous build");
    assert!(app.console_visible());
    app.toggle_focus();
    assert!(!app.console_visible());
    assert_eq!(app.visible_panes(1440.0), (false, false));
    app.toggle_console();
    assert!(app.console_visible());
    app.toggle_console();
    assert!(!app.console_visible());
    app.toggle_focus();
    assert!(app.console_visible());
    assert_eq!(app.visible_panes(1440.0), (true, true));
    assert_eq!(app.out_log.messages().next().unwrap().0, "Previous build");
    app.toggle_focus();
    app.reveal_console();
    assert!(app.console_visible());
}

#[test]
fn double_click_restores_only_the_divider_under_the_pointer() {
    let ctx = egui::Context::default();
    theme::install_fonts(&ctx);
    theme::apply(&ctx, ThemeMode::Dark, 1.0);
    let size = Vec2::new(1100.0, 700.0);
    let screen = egui::Rect::from_min_size(egui::Pos2::ZERO, size);
    let left = egui::Id::new("left_pane");
    let right = egui::Id::new("right_pane");
    for id in [left, right] {
        let rect = egui::Rect::from_min_size(screen.min, Vec2::new(325.0, size.y));
        ctx.data_mut(|data| data.insert_persisted(id, egui::panel::PanelState { rect }));
    }
    let pos = egui::pos2(323.0, 350.0);
    for frame in 0..6 {
        let mut events = vec![egui::Event::PointerMoved(pos)];
        if (1..=4).contains(&frame) {
            events.push(egui::Event::PointerButton {
                pos,
                button: egui::PointerButton::Primary,
                pressed: frame % 2 == 1,
                modifiers: egui::Modifiers::NONE,
            });
        }
        let _ = ctx.run(egui::RawInput {
            screen_rect: Some(screen), time: Some(frame as f64 / 60.0), events, ..Default::default()
        }, |ctx| {
            let panel = egui::SidePanel::left("left_pane").default_width(250.0)
                .frame(theme::panel_frame()).show(ctx, |ui| ui.set_min_width(ui.available_width()));
            theme::resize_grip(&panel.response, egui::panel::Side::Left, "left_pane");
            // A drag-sensitive divider follows the pointer on press.
            if frame == 0 { assert_eq!(panel.response.rect.width(), 325.0); }
            if frame == 5 { assert_eq!(panel.response.rect.width(), 250.0); }
        });
    }
    assert_eq!(egui::panel::PanelState::load(&ctx, right).unwrap().size().x, 325.0);
}

#[test]
fn compact_pane_switching_and_focus_preserve_wide_layout() {
    let ctx = egui::Context::default();
    let old: StudioSettings = serde_json::from_str(r#"{"show_flow_panel":false}"#).unwrap();
    let mut app = StudioApp::with_settings(&ctx, old);
    assert!(app.settings.high_pane_contrast);
    assert_eq!(app.visible_panes(1440.0), (true, false));
    app.set_pane(EditorPane::Build, true, 1100.0);
    assert_eq!(app.visible_panes(1100.0), (false, true));
    assert_eq!(app.visible_panes(1160.0), (true, false));
    app.focus_editor = true;
    assert_eq!(app.visible_panes(1440.0), (false, false));
    app.set_pane(EditorPane::Files, true, 1100.0);
    assert_eq!(app.page, Page::Editor);
    assert_eq!(app.visible_panes(1100.0), (true, false));
    app.settings.show_files_panel = false;
    app.settings.show_flow_panel = true;
    assert_eq!(app.visible_panes(1440.0), (false, true));
    assert_eq!(app.visible_panes(1100.0), (true, false));
}

#[test]
fn pane_shortcuts_switch_compact_slots_and_leave_wide_preferences_alone() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.project = Some(Project {
        name: "demo".into(), dir: "demo".into(), explorer: Default::default(), files: vec![],
    });
    app.page = Page::Reports;
    app.settings.show_flow_panel = false;
    assert_eq!(app.pane_action(EditorPane::Files, 1440.0), Some(true));
    let press = |app: &mut StudioApp, key| {
        let modifiers = egui::Modifiers { ctrl: true, command: true, ..Default::default() };
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1100.0, 700.0))),
            modifiers,
            events: vec![egui::Event::Key { key, physical_key: None, pressed: true, repeat: false, modifiers }],
            ..Default::default()
        };
        let _ = ctx.run(input, |ctx| app.handle_shortcuts(ctx));
    };
    press(&mut app, egui::Key::Num2);
    assert_eq!(app.page, Page::Editor);
    assert_eq!(app.visible_panes(1100.0), (false, true));
    assert_eq!(app.pane_action(EditorPane::Build, 1100.0), None);
    assert_eq!(app.pane_action(EditorPane::Files, 1100.0), Some(true));
    press(&mut app, egui::Key::Num2);
    assert_eq!(app.visible_panes(1100.0), (false, true));
    app.toggle_focus();
    press(&mut app, egui::Key::Num1);
    assert_eq!(app.visible_panes(1100.0), (true, false));
    assert_eq!(app.visible_panes(1440.0), (true, false));
    assert_eq!(app.pane_action(EditorPane::Files, 1440.0), Some(false));
    assert_eq!(app.pane_action(EditorPane::Build, 1440.0), Some(true));
}

#[test]
fn narrow_editor_panes_keep_headers_and_actions_visible_while_scrolling() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let files = (0..50).map(|i| PathBuf::from(format!("unit_{i:02}.sv"))).collect::<Vec<_>>();
    app.project = Some(Project {
        name: "very_long_project_name".repeat(12),
        dir: PathBuf::new(),
        explorer: explorer::FileList::new(&files),
        files,
    });
    app.failed_stage = Some("synth".into());
    for (flow, width) in [(false, 230.0), (true, 260.0)] {
        let mut draw = |events| {
            let input = egui::RawInput {
                screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(width, 180.0))),
                events,
                ..Default::default()
            };
            ctx.run(input, |ctx| {
                egui::CentralPanel::default().frame(theme::panel_frame()).show(ctx, |ui| {
                    if flow {
                        app.flow_panel(ui, ctx);
                    } else {
                        app.explorer(ui);
                    }
                });
            })
        };
        let items = if flow {
            ["Results", "Failed", icon::ARROWS_LEFT_RIGHT]
        } else {
            [icon::FILE_PLUS, icon::ARROWS_CLOCKWISE, icon::ARROWS_LEFT_RIGHT]
        };
        let positions = |frame: egui::FullOutput| {
            items.map(|label| {
                let area = frame.shapes.iter().find_map(|s| match &s.shape {
                    egui::Shape::Text(t) if t.galley.text() == label => Some(t.visual_bounding_rect()),
                    _ => None,
                }).unwrap_or_else(|| panic!("missing {label}"));
                assert!(area.left() >= 0.0 && area.right() <= width && area.top() >= 0.0 && area.bottom() <= 42.0,
                        "header {label} outside {width} px pane at {area:?}");
                area
            })
        };
        draw(vec![]);
        let before = positions(draw(vec![]));
        assert!(before.windows(2).all(|pair| pair[0].right() < pair[1].left()));
        draw(vec![
            egui::Event::PointerMoved(egui::pos2(90.0, 170.0)),
            egui::Event::MouseWheel {
                unit: egui::MouseWheelUnit::Point,
                delta: Vec2::new(0.0, -110.0),
                modifiers: egui::Modifiers::NONE,
            },
        ]);
        assert_eq!(before, positions(draw(vec![])));
    }
}

/// Run with --release and --nocapture to measure list layout without a GPU.
#[test]
fn project_list_redraw_cost() {
    for count in [8, 1000, 5000] {
        let ctx = egui::Context::default();
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        let files: Vec<PathBuf> = (0..count)
            .map(|i| PathBuf::from(format!("demo/rtl_block_{i:05}.sv")))
            .collect();
        app.project = Some(Project {
            dir: "demo".into(),
            name: "demo".into(),
            explorer: explorer::FileList::new(&files),
            files,
        });
        app.page = Page::Editor;
        for quick in [false, true] {
            let (view, size) = if quick {
                app.commands.show();
                ("Quick Open", Vec2::new(1440.0, 900.0))
            } else {
                ("Explorer", Vec2::new(250.0, 710.0))
            };
            let mut samples = Vec::new();
            for frame in 0..36 {
                let input = egui::RawInput {
                    screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, size)),
                    ..Default::default()
                };
                let start = Instant::now();
                let output = ctx.run(input, |ctx| {
                    if quick {
                        app.command_dialog(ctx);
                    } else {
                        egui::CentralPanel::default().show(ctx, |ui| app.explorer(ui));
                    }
                });
                if frame >= 5 {
                    samples.push(start.elapsed());
                    // Allow decoration changes, but catch painting the entire project.
                    assert!(output.shapes.len() < 250, "{view} drew too many shapes");
                }
            }
            samples.sort_unstable();
            println!("{view}, {count} files, median redraw {:?}", samples[samples.len() / 2]);
        }
    }
}

#[test]
fn gowin_fast_build_keeps_the_exact_part_after_reload() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let scratch = Scratch::new();
    app.db.bundled_share = Some(scratch.0.clone());
    let part = "GW1N-9C:GW1N-LV9LQ144C6/I5";
    fs::write(scratch.0.join("design.cfg"),
        format!("DEVICE={part}\nPACKAGE=LQFP144\nFAMILY=gowin\nTOP=fir\nFREQ=50\n")).unwrap();
    app.project = Some(Project {
        name: "Filter".into(), dir: scratch.0.clone(), explorer: explorer::FileList::new(&[]), files: Vec::new(),
    });
    app.load_target(&scratch.0);
    assert_eq!(app.flow(), "gowin");
    assert_eq!(app.objective, core::Objective::Performance);
    for mode in [core::Objective::FastBuild, core::Objective::MinimumArea] {
        app.objective = mode;
        assert!(app.save_project_cfg());
        app.objective = core::Objective::Performance;
        app.load_target(&scratch.0);
        assert_eq!(app.objective, mode);
        assert_eq!(app.device, part);
        assert_eq!(app.package, "LQFP144");
    }
}

#[test]
fn artix7_area_objective_survives_project_reload() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let scratch = Scratch::new();
    app.db.bundled_share = Some(scratch.0.clone());
    fs::write(scratch.0.join("design.cfg"),
        "DEVICE=XC7A35T\nPACKAGE=CPG236\nSPEED=1\nFAMILY=artix7\nTOP=counter\nFREQ=100\n").unwrap();
    app.project = Some(Project {
        name: "Artix".into(), dir: scratch.0.clone(), explorer: explorer::FileList::new(&[]), files: Vec::new(),
    });
    app.load_target(&scratch.0);
    assert_eq!(app.flow(), "artix7");
    assert_eq!(app.objective, core::Objective::Performance);
    for mode in [core::Objective::Balanced, core::Objective::FastBuild] {
        app.objective = mode;
        assert!(app.save_project_cfg());
        app.objective = core::Objective::Performance;
        app.load_target(&scratch.0);
        assert_eq!(app.objective, mode);
    }
}

#[test]
fn objective_is_saved_per_ecp5_project_and_resets_for_existing_projects() {
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    let scratch = Scratch::new();
    app.db.bundled_share = Some(scratch.0.clone());
    let original = "DEVICE=25k\nPACKAGE=CABGA381\nFAMILY=ecp5\nTOP=top\nFREQ=50\n";
    fs::write(scratch.0.join("design.cfg"), original).unwrap();
    app.project = Some(Project {
        name: "test".into(), dir: scratch.0.clone(), explorer: explorer::FileList::new(&[]), files: Vec::new(),
    });
    app.load_target(&scratch.0);
    assert_eq!(app.flow(), "ecp5");
    assert_eq!(app.objective, core::Objective::Performance);
    app.objective = core::Objective::MinimumArea;
    assert!(app.save_project_cfg());
    app.objective = core::Objective::Automatic;
    app.load_target(&scratch.0);
    assert_eq!(app.objective, core::Objective::MinimumArea);
    let other = Scratch::new();
    fs::write(other.0.join("design.cfg"), original).unwrap();
    app.load_target(&other.0);
    assert_eq!(app.objective, core::Objective::Performance);
}

/// F12 with the caret at `caret` of tab `from`. Returns the tab, line and name where it ends.
fn go_to_definition(app: &mut StudioApp, from: usize, caret: &str) -> (String, usize, String) {
    let ctx = egui::Context::default();
    app.editor.active = from;
    let text = app.editor.tabs[from].content.clone();
    app.editor.cursor_char_idx = text[..text.find(caret).expect("caret text")].chars().count();
    app.editor.request_goto_def = true;
    app.handle_editor_requests(&ctx);
    let tab = &app.editor.tabs[app.editor.active];
    (tab.name.clone(), app.editor.cursor_line, app.editor.word_under_cursor().unwrap_or_default())
}

#[test]
fn f12_opens_the_definition_and_not_a_use_in_an_earlier_tab() {
    let scratch = Scratch::new();
    let mut app = StudioApp::with_settings(&egui::Context::default(), StudioSettings::default());
    app.editor.close_all();
    app.editor.new_tab("top.v", "module top(input clk);\n  wire [WIDTH-1:0] level;\n  pwm_core #(.W(8)) u_pwm (.clk(clk));\n  filter u_f (.clk(clk));\nendmodule\n", crate::editor::Lang::Verilog);
    app.editor.new_tab("tb.v", "module tb;\n  reg clk;\n  top dut(.clk(clk));\nendmodule\n", crate::editor::Lang::Verilog);
    app.editor.new_tab("pwm_core.v", "`include \"sizes.v\"\nmodule pwm_core #(parameter W = 4) (input clk);\nendmodule\n", crate::editor::Lang::Verilog);
    app.editor.new_tab("sizes.v", "localparam WIDTH = 8;\n", crate::editor::Lang::Verilog);
    app.editor.new_tab("top.vhd", "architecture rtl of top is\n  component regs is port (clk : in std_logic); end component;\nbegin\n  u_regs : regs port map (clk);\nend;\n", crate::editor::Lang::Vhdl);
    app.editor.new_tab("regs.vhd", "library ieee;\nentity regs is\nend;\n", crate::editor::Lang::Vhdl);
    let file = scratch.file("filter.v");
    fs::write(&file, "// filter\nmodule filter(input clk);\nendmodule\n").unwrap();
    app.project = Some(Project {
        dir: scratch.0.clone(), name: "demo".into(), explorer: explorer::FileList::new(&[file.clone()]), files: vec![file],
    });
    let at = |tab: &str, line, text: &str| (tab.to_owned(), line, text.to_owned());
    assert_eq!(go_to_definition(&mut app, 0, "pwm_core #"), at("pwm_core.v", 2, "pwm_core"));
    // A width in square brackets is a use, also in a line that declares something else.
    assert_eq!(go_to_definition(&mut app, 0, "WIDTH-1"), at("sizes.v", 1, "WIDTH"));
    // A VHDL component repeats the entity.
    assert_eq!(go_to_definition(&mut app, 4, "regs port map"), at("regs.vhd", 2, "regs"));
    // The file of the caret comes first when several files declare the name.
    assert_eq!(go_to_definition(&mut app, 1, "clk));"), at("tb.v", 2, "clk"));
    // An instance has no other declaration.
    assert_eq!(go_to_definition(&mut app, 0, "u_pwm"), at("top.v", 3, "u_pwm"));
    // A file of the project that is not open yet.
    assert_eq!(go_to_definition(&mut app, 0, "filter u_f"), at("filter.v", 2, "filter"));
}

/// Drives a page with the mouse. A text counts as visible only if none of it is clipped.
struct Clicker(egui::Context);

impl Clicker {
    fn new() -> Self {
        let ctx = egui::Context::default();
        theme::install_fonts(&ctx);
        Self(ctx)
    }

    fn draw(&self, events: Vec<egui::Event>, ui: &mut dyn FnMut(&egui::Context)) -> Vec<(String, egui::Rect)> {
        fn texts(shape: &egui::Shape, clip: egui::Rect, out: &mut Vec<(String, egui::Rect)>) {
            match shape {
                egui::Shape::Vec(v) => v.iter().for_each(|s| texts(s, clip, out)),
                egui::Shape::Text(t) if clip.contains_rect(t.visual_bounding_rect()) => {
                    out.push((t.galley.text().to_owned(), t.visual_bounding_rect()));
                }
                _ => {}
            }
        }
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1100.0, 900.0))),
            events,
            ..Default::default()
        };
        let mut out = Vec::new();
        for s in self.0.run(input, |ctx| ui(ctx)).shapes {
            texts(&s.shape, s.clip_rect, &mut out);
        }
        out
    }

    fn click(&self, label: &str, ui: &mut dyn FnMut(&egui::Context)) {
        self.draw(vec![], ui);
        self.draw(vec![], ui);
        let texts = self.draw(vec![], ui);
        let pos = texts.iter().rev().find(|(s, _)| s == label)
            .unwrap_or_else(|| panic!("{label} is not visible in {texts:?}")).1.center();
        for pressed in [true, false] {
            self.draw(vec![egui::Event::PointerMoved(pos), egui::Event::PointerButton {
                pos, pressed, button: egui::PointerButton::Primary, modifiers: egui::Modifiers::NONE,
            }], ui);
        }
    }

    fn texts(&self, ui: &mut dyn FnMut(&egui::Context)) -> Vec<String> {
        self.draw(vec![], ui);
        self.draw(vec![], ui).into_iter().map(|(s, _)| s).collect()
    }
}

#[test]
fn the_device_filter_of_a_new_project_accepts_clicks_and_text() {
    let devices = core::read_devices(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap());
    let mut dialog = workspace::NewProjectWizard::new(PathBuf::new());
    dialog.open = true;
    let mut ui = |ctx: &egui::Context| { dialog.ui(ctx, &devices); };
    let mouse = Clicker::new();
    mouse.click("Device only", &mut ui);
    mouse.click("iCE40UP5K", &mut ui);
    mouse.click("Filter by part or family", &mut ui);
    mouse.draw(vec![egui::Event::Text("lfe5u-45".into())], &mut ui);
    let texts = mouse.texts(&mut ui);
    let listed: Vec<_> = texts.iter().filter(|s| s.contains("   ")).collect();
    assert!(!listed.is_empty() && listed.iter().all(|s| s.starts_with("LFE5U-45")), "{texts:?}");
    let choice = listed[0].clone();
    mouse.click(&choice, &mut ui);
    let texts = mouse.texts(&mut ui);
    assert!(!texts.contains(&choice), "the list stays open: {texts:?}");
    assert!(texts.iter().any(|s| s.starts_with("LFE5U-45")), "{texts:?}");
}

#[test]
fn copy_verilog_stays_visible_when_the_memory_file_exists() {
    let scratch = Scratch::new();
    fs::write(scratch.0.join("rom_init.hex"), "00\n").unwrap();
    let mut hub = wizards::WizardsHub::default();
    hub.set_context(wizards::WizardContext {
        flow: "ice40".into(), device: "iCE40HX1K".into(), package: "tq144".into(),
        project_dir: Some(scratch.0.clone()), ..Default::default()
    });
    let mut ui = |ctx: &egui::Context| {
        egui::CentralPanel::default().show(ctx, |ui| { hub.ui(ui); });
    };
    let mouse = Clicker::new();
    mouse.click("Memory", &mut ui);
    mouse.texts(&mut ui);
    let texts = mouse.draw(vec![], &mut ui);
    // The memory contents on the right cover everything from their title on. A form label has the same text.
    let at = |label: &str| texts.iter().rev().find(|(s, _)| s.contains(label)).unwrap_or_else(|| panic!("{label}: {texts:?}")).1;
    for label in ["Add to project", "Copy Verilog", "rom_init.hex already exists"] {
        assert!(at(label).right() < at("Contents").left(), "{label}: {texts:?}");
    }
    assert!((at("Add to project").center().y - at("Copy Verilog").center().y).abs() < 2.0);
}

#[test]
fn verilog_build_with_vhdl_testbench_does_not_prompt_for_ghdl() {
    let ctx = egui::Context::default();
    let scratch = Scratch::new();
    let proj = scratch.0.join("proj");
    fs::create_dir_all(&proj).unwrap();
    fs::write(proj.join("design.cfg"), "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=demo\nFREQ=12\n").unwrap();
    fs::write(proj.join("demo.v"), "module demo(input clk, output reg q); always @(posedge clk) q <= ~q; endmodule\n").unwrap();
    fs::write(proj.join("tb_demo.vhd"), "entity tb_demo is end entity;\n").unwrap();

    // Fake bundled share containing icebox (so iCE40 DB is satisfied) with no ghdl binary.
    let fake_share = scratch.0.join("tc/share");
    fs::create_dir_all(fake_share.join("icebox")).unwrap();

    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.root = scratch.0.join("empty_root");
    app.wsl_distro = None;
    app.db = db_panel::DbManager::new(Some(fake_share));
    app.do_open_project(&proj, &ctx);
    assert!(app.project.as_ref().unwrap().files.iter().any(|p| p.ends_with("tb_demo.vhd")));

    app.build_at_effort(&ctx, false, Effort::Default, None);
    assert!(!app.db.prompt_open(), "tb_demo.vhd must not trigger the GHDL prompt on a Verilog build");
    assert!(app.building);
    app.cancel_build();
}

#[test]
fn auto_sim_mode_selects_vhdl_for_differential_clock_boards() {
    for board_id in ["kc705", "zc706", "redpitaya"] {
        let board = workspace::BOARD_PRESETS.iter().find(|b| b.id == board_id).unwrap();
        let files = workspace::generate_project_files(
            "blinky",
            &board.target(),
            workspace::ProjectTemplate::Blinky,
            workspace::ProjectLang::Vhdl,
        );
        assert!(
            files.iter().any(|(n, _)| n == "fpgaflow_ibufds.v"),
            "{board_id} VHDL should generate fpgaflow_ibufds.v"
        );
        let paths: Vec<PathBuf> = files.iter().map(|(n, _)| PathBuf::from(n)).collect();
        assert_eq!(
            auto_sim_mode(&paths, "blinky", None, SimMode::Rtl),
            SimMode::Vhdl,
            "{board_id} must auto-select GHDL despite fpgaflow_ibufds.v"
        );
    }
    // Pure Verilog stays RTL; explicit PostPnr is preserved; explicit testbenches switch Rtl <-> Vhdl in BOTH directions.
    let mixed = ["top.v", "top.vhd", "tb_top.v", "tb_top.sv", "tb_top.vhd"].map(PathBuf::from);
    assert_eq!(auto_sim_mode(&mixed, "top", Some(Path::new("tb_top.vhd")), SimMode::Rtl), SimMode::Vhdl);
    assert_eq!(auto_sim_mode(&mixed, "top", Some(Path::new("tb_top.v")), SimMode::Vhdl), SimMode::Rtl);
    assert_eq!(auto_sim_mode(&mixed, "top", Some(Path::new("tb_top.sv")), SimMode::Vhdl), SimMode::Rtl);
    assert_eq!(auto_sim_mode(&mixed, "top", None, SimMode::Vhdl), SimMode::Vhdl);
    assert_eq!(auto_sim_mode(&mixed, "top", Some(Path::new("tb_top.v")), SimMode::PostPnr), SimMode::PostPnr);
    assert_eq!(auto_sim_mode(&mixed, "top", None, SimMode::PostPnr), SimMode::PostPnr);

    // UI selection helper switches Rtl <-> Vhdl in both directions while keeping explicit PostPnr.
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.sim_mode = SimMode::Rtl;
    app.select_sim_tb(Some(PathBuf::from("tb_top.vhd")));
    assert_eq!(app.sim_mode, SimMode::Vhdl);
    app.select_sim_tb(Some(PathBuf::from("tb_top.v")));
    assert_eq!(app.sim_mode, SimMode::Rtl);
    app.sim_mode = SimMode::PostPnr;
    app.select_sim_tb(Some(PathBuf::from("tb_top.v")));
    assert_eq!(app.sim_mode, SimMode::PostPnr);

    // Freshly generated testbench switches OUT of PostPnr into matching RTL/VHDL mode so F5 runs it immediately.
    app.sim_mode = SimMode::PostPnr;
    app.editor.generated_tb = Some(PathBuf::from("tb_demo.v"));
    app.handle_editor_requests(&ctx);
    assert_eq!(app.sim_mode, SimMode::Rtl);
    assert_eq!(app.sim_tb, Some(PathBuf::from("tb_demo.v")));

    app.sim_mode = SimMode::PostPnr;
    app.editor.generated_tb = Some(PathBuf::from("tb_demo.vhd"));
    app.handle_editor_requests(&ctx);
    assert_eq!(app.sim_mode, SimMode::Vhdl);
    assert_eq!(app.sim_tb, Some(PathBuf::from("tb_demo.vhd")));
}

#[test]
fn page_program_hides_detect_when_programming_is_disabled() {
    let ctx = egui::Context::default();
    let draw_texts = |device: &str, package: &str| {
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        app.device = device.into();
        app.package = package.into();
        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1100.0, 800.0))),
            ..Default::default()
        };
        ctx.run(input, |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| app.page_program(ui, ctx));
        })
        .shapes
        .into_iter()
        .filter_map(|s| match s.shape {
            egui::Shape::Text(t) => Some(t.galley.text().to_owned()),
            _ => None,
        })
        .collect::<Vec<_>>()
    };
    let is_detect_btn = |s: &str| s == "Detect" || s.ends_with("  Detect");
    for (dev, pkg) in [("iCE40UP5K", "sg48"), ("LFE5U-25F", "CABGA381")] {
        let texts = draw_texts(dev, pkg);
        assert!(texts.iter().any(|s| is_detect_btn(s)), "{dev} should show Detect button: {texts:?}");
    }
    for (dev, pkg) in [
        ("XC7A35T", "CPG236"),
        ("GW1NR-9C", "QFN88P"),
        ("CCGM1A1", "FBGA324"),
        ("5CSEBA6U23I7", "U23"),
    ] {
        let texts = draw_texts(dev, pkg);
        assert!(!texts.iter().any(|s| is_detect_btn(s)), "{dev} should hide Detect button: {texts:?}");
    }
}

#[test]
fn active_top_ports_and_open_project_in_virtual_fpga_preload_project() {
    let scratch = Scratch::new();
    fs::write(
        scratch.0.join("design.cfg"),
        "DEVICE=LFE5U-85F\nPACKAGE=CABGA381\nTOP=top\nFREQ=25\nBOARD=ulx3s\n",
    )
    .unwrap();
    fs::write(
        scratch.0.join("sub.v"),
        "module sub(input wire a, output wire y); assign y = ~a; endmodule\n",
    )
    .unwrap();
    fs::write(
        scratch.0.join("top.v"),
        "module top(input wire clk, input wire rst_n, output wire [7:0] led, output wire uart_tx);\n  wire w;\n  sub u0(.a(rst_n), .y(w));\n  assign led = {8{w}};\n  assign uart_tx = 1'b1;\nendmodule\n",
    )
    .unwrap();
    fs::write(
        scratch.0.join("tb_top.v"),
        "module tb_top; endmodule\n",
    )
    .unwrap();

    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.do_open_project(&scratch.0, &ctx);
    assert_eq!(app.board_id, "ulx3s");
    assert_eq!(app.programmer.extra_args, "-b ulx3s");

    // Quick Win 1: active_top_ports populates real ports (with vector ranges) even if editor tabs are closed,
    // and reuses its cache without rescanning the filesystem on repeated frames.
    app.editor.close_all();
    let ports = app.active_top_ports();
    assert_eq!(
        ports,
        vec![
            wizards::WizardPort::scalar("clk", true),
            wizards::WizardPort::scalar("rst_n", true),
            wizards::WizardPort::vector("led", 7, 0, false),
            wizards::WizardPort::scalar("uart_tx", false),
        ]
    );
    let scans_after_first = app.wizard_ports_cache.fs_scans;
    for _ in 0..20 {
        assert_eq!(app.active_top_ports(), ports);
    }
    assert_eq!(
        app.wizard_ports_cache.fs_scans, scans_after_first,
        "repeated frames must reuse cached top_ports without per-frame FS scans"
    );

    // Quick Win 7: one-click Open in Virtual FPGA preloads top, deps (excluding testbench), board, and ports.
    app.open_project_in_virtual_fpga();
    assert!(app.virtual_fpga.open);
    let (board_id, custom, top, ports, files, source) = app.virtual_fpga.test_state();
    assert_eq!(board_id, "ulx3s");
    assert!(custom);
    assert_eq!(top, "top");
    assert_eq!(ports, "clk rst_n led uart_tx");
    assert_eq!(files, &[scratch.0.join("sub.v")]);
    assert!(source.contains("module top("));
    assert!(app.virtual_fpga.test_warnings().is_empty(), "{:?}", app.virtual_fpga.test_warnings());

    // Unsaved scratch edits in Virtual FPGA are preserved on reopen behind a confirmation prompt.
    app.virtual_fpga.test_edit_scratch("// my custom scratch edit\n", Some("clk led"));
    assert_eq!(app.virtual_fpga.test_scratch_state(), (true, false));
    app.open_project_in_virtual_fpga();
    assert_eq!(app.virtual_fpga.test_scratch_state(), (true, true));
    assert_eq!(app.virtual_fpga.test_state().5, "// my custom scratch edit\n");
    app.virtual_fpga.test_confirm_pending(false);
    assert_eq!(app.virtual_fpga.test_scratch_state(), (true, false));
    assert_eq!(app.virtual_fpga.test_state().5, "// my custom scratch edit\n");
    app.open_project_in_virtual_fpga();
    app.virtual_fpga.test_confirm_pending(true);
    assert_eq!(app.virtual_fpga.test_scratch_state(), (false, false));
    assert!(app.virtual_fpga.test_state().5.contains("module top("));

    // Closing the project and opening Virtual FPGA opens a clean default demo (NOT the closed project).
    app.close_project();
    app.open_project_in_virtual_fpga();
    let (_, demo_custom, _, _, demo_files, demo_src) = app.virtual_fpga.test_state();
    assert!(!demo_custom, "no-project reopen must open clean demo");
    assert!(demo_files.is_empty());
    assert!(demo_src.contains("module virtual_top"), "{demo_src}");

    // Reopen project to test chip switching & BOARD=custom transitions.
    app.do_open_project(&scratch.0, &ctx);
    // Changing the target chip away from ulx3s removes BOARD= from design.cfg and clears stale `-b ulx3s`.
    app.device = "iCE40UP5K".into();
    app.package = "sg48".into();
    assert!(app.save_project_cfg());
    assert!(app.board_id.is_empty());
    assert!(app.programmer.extra_args.is_empty());
    assert!(!fs::read_to_string(scratch.0.join("design.cfg")).unwrap().contains("BOARD="));

    // BOARD=custom is preserved within the same family, but cleared when switching to a different family.
    fs::write(
        scratch.0.join("design.cfg"),
        "DEVICE=LFE5U-85F\nPACKAGE=CABGA381\nTOP=top\nFREQ=25\nBOARD=custom\n",
    )
    .unwrap();
    app.load_target(&scratch.0);
    assert_eq!(app.board_id, "custom");
    app.device = "LFE5U-25F".into();
    app.package = "CABGA381".into();
    assert!(app.save_project_cfg());
    assert!(
        fs::read_to_string(scratch.0.join("design.cfg")).unwrap().contains("BOARD=custom"),
        "same-family change should preserve BOARD=custom"
    );
    app.device = "iCE40UP5K".into();
    app.package = "sg48".into();
    assert!(app.save_project_cfg());
    assert!(app.board_id.is_empty());
    assert!(
        !fs::read_to_string(scratch.0.join("design.cfg")).unwrap().contains("BOARD="),
        "cross-family change must clear BOARD=custom"
    );
}

#[test]
fn virtual_fpga_honors_srcs_and_dirty_child_overlays() {
    let scratch = Scratch::new();
    let proj = scratch.0.join("proj");
    let common = scratch.0.join("common");
    fs::create_dir_all(proj.join("rtl")).unwrap();
    fs::create_dir_all(&common).unwrap();
    fs::write(
        proj.join("design.cfg"),
        "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=top\nFREQ=12\nBOARD=icebreaker\nSRCS=rtl/top.v rtl/sub.v ../common/shared.v\n",
    )
    .unwrap();
    let top_path = proj.join("rtl").join("top.v");
    let sub_path = proj.join("rtl").join("sub.v");
    let shared_path = common.join("shared.v");
    let inc_path = proj.join("defs.vh");
    let hex_path = proj.join("rom.hex");
    fs::write(
        &top_path,
        "module top(input clk, output [7:0] led); wire [7:0] a, b; sub u(.y(a)); shared s(.y(b)); assign led = a ^ b; endmodule\n",
    )
    .unwrap();
    fs::write(&sub_path, "module sub(output [7:0] y); assign y = 8'h11; endmodule\n").unwrap();
    fs::write(&shared_path, "module shared(output [7:0] y); assign y = 8'h0F; endmodule\n").unwrap();
    fs::write(&inc_path, "`define VAL 8'h11\n").unwrap();
    fs::write(&hex_path, "11\n").unwrap();
    // Unlisted sibling HDL file that must NOT be pulled in when SRCS= is explicit.
    fs::write(proj.join("unused.v"), "module unused(output z); assign z = 1'b0; endmodule\n").unwrap();

    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.do_open_project(&proj, &ctx);

    // Make unsaved edits to child module, header include, and memory file.
    for (path, dirty_text) in [
        (&sub_path, "module sub(output [7:0] y); assign y = 8'hAA; endmodule\n"),
        (&inc_path, "`define VAL 8'hAA\n"),
        (&hex_path, "AA\n"),
    ] {
        app.editor.open_file(path);
        let i = app.editor.find_tab_by_path(path).unwrap();
        app.editor.tabs[i].content = dirty_text.into();
        app.editor.tabs[i].dirty = true;
    }

    app.open_project_in_virtual_fpga();
    let (board_id, custom, top, _, files, _) = app.virtual_fpga.test_state();
    assert_eq!(board_id, "icebreaker");
    assert!(custom);
    assert_eq!(top, "top");
    assert_eq!(files.len(), 2, "SRCS= must include rtl/sub.v and ../common/shared.v only: {files:?}");
    assert!(files.iter().any(|p| p.ends_with("sub.v")), "{files:?}");
    assert!(files.iter().any(|p| p.ends_with("shared.v")), "{files:?}");
    let overlays = app.virtual_fpga.test_overlays();
    assert!(overlays.get(Path::new("rtl/sub.v")).is_some_and(|s| s.contains("8'hAA")));
    assert!(overlays.get(Path::new("defs.vh")).is_some_and(|s| s.contains("8'hAA")));
    assert!(overlays.get(Path::new("rom.hex")).is_some_and(|s| s.contains("AA")));

    // Clean dependency snapshot coherence: editing clean ../common/shared.v on disk AFTER
    // preload must NOT change the snapshotted source staged into Virtual FPGA.
    assert!(
        app.virtual_fpga
            .test_dep_snapshots()
            .values()
            .any(|s| s.contains("8'h0F")),
        "clean ../common/shared.v must be snapshotted at preload time"
    );
    fs::write(&shared_path, "module shared(output [7:0] y); assign y = 8'hF0; endmodule\n").unwrap();
    let stage_dir = scratch.0.join("stage_check");
    fs::create_dir_all(&stage_dir).unwrap();
    app.virtual_fpga.test_stage_into(&stage_dir).unwrap();
    let snap_dir = stage_dir.join("snapshot");
    let staged_shared = fs::read_dir(&snap_dir)
        .unwrap()
        .flatten()
        .map(|e| e.path())
        .find(|p| p.file_name().is_some_and(|n| n.to_string_lossy().ends_with("shared.v")))
        .expect("staged snapshot for shared.v");
    assert!(
        fs::read_to_string(&staged_shared).unwrap().contains("8'h0F"),
        "staged snapshot must retain preload-time clean content, not mid-session disk drift"
    );

    // Dirty design.cfg changing BOARD=basys3 immediately switches the selected Virtual FPGA board!
    let cfg_path = proj.join("design.cfg");
    app.editor.open_file(&cfg_path);
    let cfg_i = app.editor.find_tab_by_path(&cfg_path).unwrap();
    app.editor.tabs[cfg_i].content =
        "DEVICE=XC7A35T\nPACKAGE=CPG236\nTOP=top\nFREQ=100\nBOARD=basys3\nSRCS=rtl/top.v rtl/sub.v ../common/shared.v\n".into();
    app.editor.tabs[cfg_i].dirty = true;
    app.open_project_in_virtual_fpga();
    assert_eq!(
        app.virtual_fpga.test_state().0,
        "basys3",
        "dirty BOARD= in design.cfg must select matching Virtual FPGA board"
    );

    // Explicit TOP= in design.cfg that cannot be found returns a clear error instead of falling back.
    app.virtual_fpga.open = false;
    app.editor.tabs[cfg_i].content =
        "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=does_not_exist\nFREQ=12\nSRCS=rtl/top.v rtl/sub.v\n".into();
    app.editor.tabs[cfg_i].dirty = true;
    app.open_project_in_virtual_fpga();
    assert!(
        !app.virtual_fpga.open,
        "missing explicit TOP in design.cfg must error instead of opening an unrelated module"
    );

    // Missing SRCS entry in dirty design.cfg surfaces an error cleanly instead of opening a broken session.
    app.virtual_fpga.open = false;
    app.editor.tabs[cfg_i].content =
        "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=top\nFREQ=12\nSRCS=rtl/top.v rtl/missing.v\n".into();
    app.editor.tabs[cfg_i].dirty = true;
    app.open_project_in_virtual_fpga();
    assert!(!app.virtual_fpga.open, "missing SRCS file must not open a broken Virtual FPGA session");
}

#[test]
fn dfu_boards_force_flash_destination_and_confirm_text_in_program_page() {
    fn collect_text(shape: &egui::Shape, out: &mut Vec<String>) {
        match shape {
            egui::Shape::Vec(v) => v.iter().for_each(|s| collect_text(s, out)),
            egui::Shape::Text(t) => out.push(t.galley.text().to_owned()),
            _ => {}
        }
    }
    let ctx = egui::Context::default();
    theme::install_fonts(&ctx);
    for (board_id, device, package, other_tool) in [
        ("fomu", "iCE40UP5K", "uwg30", "iceprog"),
        ("orangecrab", "LFE5U-25F", "CSFBGA285", "ecpprog"),
        ("orangecrab02", "LFE5U-25F", "CSFBGA285", "ecpprog"),
    ] {
        let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
        app.device = device.into();
        app.package = package.into();
        app.board_id = board_id.into();
        app.programmer.detected = true;
        // Both native FTDI tool AND openFPGALoader detected: DFU board must default to openFPGALoader!
        app.programmer.tools = vec![
            (other_tool.into(), "1.0".into()),
            ("openFPGALoader".into(), "0.12".into()),
        ];
        app.prog_tool.clear();
        app.programmer.flash_mode = false; // Even if previously SRAM, DFU board MUST force flash!

        let input = egui::RawInput {
            screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1000.0, 720.0))),
            ..Default::default()
        };
        let mut texts = Vec::new();
        for s in ctx
            .run(input.clone(), |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| app.page_program(ui, ctx));
            })
            .shapes
        {
            collect_text(&s.shape, &mut texts);
        }
        assert_eq!(app.prog_tool, "openFPGALoader", "{board_id} should default to openFPGALoader when multiple tools exist");
        assert!(app.programmer.flash_mode, "{board_id} must force flash_mode=true");
        assert!(
            texts.iter().any(|s| s.contains("USB DFU")),
            "{board_id} should explain DFU flash behavior: {texts:?}"
        );
        assert!(
            texts.iter().any(|s| s.contains("Write flash")),
            "{board_id} action button should say Write flash: {texts:?}"
        );
        assert!(
            !texts.iter().any(|s| s.contains("Load SRAM")),
            "{board_id} must not present Load SRAM action: {texts:?}"
        );

        // Passing non-transport options like `-v` still enforces DFU flash-only!
        app.programmer.extra_args = "-v".into();
        app.programmer.flash_mode = false;
        texts.clear();
        for s in ctx
            .run(input.clone(), |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| app.page_program(ui, ctx));
            })
            .shapes
        {
            collect_text(&s.shape, &mut texts);
        }
        assert!(app.programmer.flash_mode, "{board_id} with -v must still force flash_mode=true");
        assert!(texts.iter().any(|s| s.contains("USB DFU")), "{texts:?}");

        // Passing contradictory `-b fomu -m` surfaces the Flash/SRAM conflict clearly.
        app.programmer.extra_args = "-b fomu -m".into();
        texts.clear();
        for s in ctx
            .run(input.clone(), |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| app.page_program(ui, ctx));
            })
            .shapes
        {
            collect_text(&s.shape, &mut texts);
        }
        assert!(
            texts.iter().any(|s| s.contains("conflicts with Flash")),
            "{board_id} with `-b fomu -m` must surface conflicting destination warning: {texts:?}"
        );
        app.programmer.extra_args.clear();

        // Confirmation dialog for a DFU command always warns about permanent flash write.
        app.programmer.pending_cmd = workspace::build_prog_command_with_board(
            &app.root,
            "openFPGALoader",
            &app.flow(),
            Some(board_id),
            Path::new("top.bin"),
            true,
            "",
        )
        .unwrap();
        app.programmer.pending_bitstream = "top.bin".into();
        app.programmer.pending_flash = true;
        app.programmer.pending_dfu = true;
        app.programmer.confirm_open = true;
        let mut conf_texts = Vec::new();
        for _ in 0..2 {
            conf_texts.clear();
            for s in ctx
                .run(input.clone(), |ctx| app.program_confirm_dialog(ctx))
                .shapes
            {
                collect_text(&s.shape, &mut conf_texts);
            }
        }
        assert!(
            conf_texts.iter().any(|s| s.contains("Write flash?")),
            "{board_id} confirm dialog must say Write flash?: {conf_texts:?}"
        );
        assert!(
            conf_texts.iter().any(|s| s.contains("USB DFU")),
            "{board_id} confirm dialog must explain DFU flash write: {conf_texts:?}"
        );
        assert!(
            !conf_texts.iter().any(|s| s.contains("Load SRAM")),
            "{board_id} confirm dialog must never say Load SRAM: {conf_texts:?}"
        );
    }
}

#[test]
fn page_ip_reuses_ports_and_constraints_cache_without_per_frame_fs_calls() {
    let scratch = Scratch::new();
    fs::write(
        scratch.0.join("design.cfg"),
        "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=top\nFREQ=12\n",
    )
    .unwrap();
    let top_p = scratch.0.join("top.v");
    let sub_p = scratch.0.join("sub.v");
    let pcf_p = scratch.0.join("top.pcf");
    fs::write(&top_p, "module top(input clk, output [3:0] led); endmodule\n").unwrap();
    fs::write(&sub_p, "module sub(input a, output b); assign b = a; endmodule\n").unwrap();
    fs::write(&pcf_p, "set_io clk 35\n").unwrap();

    let ctx = egui::Context::default();
    theme::install_fonts(&ctx);
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.do_open_project(&scratch.0, &ctx);
    for p in [&top_p, &sub_p, &pcf_p, &scratch.0.join("design.cfg")] {
        app.editor.open_file(p);
    }
    assert!(app.editor.tabs.len() >= 4);

    let input = egui::RawInput {
        screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1100.0, 720.0))),
        ..Default::default()
    };
    // Frame 1 primes the cache (ports, constraints_file, and tab membership).
    let _ = ctx.run(input.clone(), |ctx| {
        egui::CentralPanel::default().show(ctx, |ui| app.page_ip(ui));
    });
    let scans_after_1 = app.wizard_ports_cache.fs_scans;
    assert_eq!(app.wizard_ports_cache.constraints_file.as_deref(), Some("top.pcf"));

    // Frames 2..20 across all 6 tabs (Library, IpCores, Diagram, Clocking, Constraints, Memory)
    // must perform ZERO additional filesystem checks in BOTH StudioApp AND WizardsHub!
    for tab in [
        wizards::WizardTab::Library,
        wizards::WizardTab::IpCores,
        wizards::WizardTab::Diagram,
        wizards::WizardTab::Clocking,
        wizards::WizardTab::Constraints,
        wizards::WizardTab::Memory,
    ] {
        app.wizards.tab = tab;
        // Frame 1 on this tab primes the tab's file-exists / existing-constraints cache.
        let _ = ctx.run(input.clone(), |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| app.page_ip(ui));
        });
        let wiz_fs_after_1 = app.wizards.fs_check_count();
        let scans_after_tab = app.wizard_ports_cache.fs_scans;
        let tab_fs_after_tab = app.wizard_ports_cache.tab_filter.fs_check_count();
        for _ in 0..20 {
            let _ = ctx.run(input.clone(), |ctx| {
                egui::CentralPanel::default().show(ctx, |ui| app.page_ip(ui));
            });
        }
        assert_eq!(
            app.wizards.fs_check_count(),
            wiz_fs_after_1,
            "WizardsHub tab {tab:?} must not call is_file/read_to_string every frame"
        );
        assert_eq!(
            app.wizard_ports_cache.fs_scans, scans_after_tab,
            "page_ip must not scan project_dir every frame on {tab:?}"
        );
        assert_eq!(
            app.wizard_ports_cache.tab_filter.fs_check_count(),
            tab_fs_after_tab,
            "editor_sources_hash_cached must not call is_dir/canonicalize per tab every frame"
        );
    }

    // Absent constraints file on Constraints tab must ALSO cache cleanly (0 per-frame FS calls)!
    fs::remove_file(&pcf_p).unwrap();
    app.fs_rev = app.fs_rev.wrapping_add(1);
    app.wizards.tab = wizards::WizardTab::Constraints;
    let _ = ctx.run(input.clone(), |ctx| {
        egui::CentralPanel::default().show(ctx, |ui| app.page_ip(ui));
    });
    let absent_wiz_fs = app.wizards.fs_check_count();
    let absent_scans = app.wizard_ports_cache.fs_scans;
    let absent_tab_fs = app.wizard_ports_cache.tab_filter.fs_check_count();
    assert_eq!(absent_scans, scans_after_1 + 1);
    for _ in 0..20 {
        let _ = ctx.run(input.clone(), |ctx| {
            egui::CentralPanel::default().show(ctx, |ui| app.page_ip(ui));
        });
    }
    assert_eq!(
        app.wizards.fs_check_count(),
        absent_wiz_fs,
        "absent constraints file must be cached instead of hitting read_to_string every frame"
    );
    assert_eq!(app.wizard_ports_cache.fs_scans, absent_scans);
    assert_eq!(app.wizard_ports_cache.tab_filter.fs_check_count(), absent_tab_fs);
}

#[test]
fn virtual_fpga_canonical_srcs_identity_and_isolated_data_header_snapshots() {
    let scratch = Scratch::new();
    let proj = scratch.0.join("proj");
    let ext_common = scratch.0.join("common");
    let proj_common = proj.join("common");
    let rtl_dir = proj.join("rtl");
    fs::create_dir_all(&ext_common).unwrap();
    fs::create_dir_all(&proj_common).unwrap();
    fs::create_dir_all(&rtl_dir).unwrap();

    fs::write(
        proj.join("design.cfg"),
        "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=top\nFREQ=12\nBOARD=icebreaker\nSRCS=rtl/top.v ../common/shared.v\n",
    )
    .unwrap();
    let top_path = rtl_dir.join("top.v");
    let ext_shared = ext_common.join("shared.v");
    let local_shared = proj_common.join("shared.v");
    let nested_hdr = rtl_dir.join("defs.vh");
    let ext_hdr = ext_common.join("ext_defs.vh");
    let rom_hex = proj.join("rom.hex");
    let rom_bin = proj.join("data.bin");

    fs::write(
        &top_path,
        "`include \"defs.vh\"\nmodule top(input clk, output [7:0] led); reg [7:0] r [0:0]; initial $readmemh(\"rom.hex\", r); wire [7:0] s; shared u(.y(s)); assign led = s ^ `NESTED_VAL; endmodule\n",
    )
    .unwrap();
    fs::write(
        &ext_shared,
        "`include \"ext_defs.vh\"\nmodule shared(output [7:0] y); assign y = `EXT_VAL; endmodule\n",
    )
    .unwrap();
    fs::write(&local_shared, "module shared(output [7:0] y); assign y = 8'hEE; endmodule\n").unwrap();
    fs::write(&nested_hdr, "`define NESTED_VAL 8'h5A\n").unwrap();
    fs::write(&ext_hdr, "`define EXT_VAL 8'h3C\n").unwrap();
    fs::write(&rom_hex, "A5\n").unwrap();
    fs::write(&rom_bin, [0xDEu8, 0xAD, 0xBE, 0xEF]).unwrap();

    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.do_open_project(&proj, &ctx);

    // Open BOTH `../common/shared.v` (clean) AND `project/common/shared.v` (dirty with bogus marker).
    // Canonical identity must prevent `../common/shared.v` from ever grabbing `project/common/shared.v`!
    app.editor.open_file(&ext_shared);
    app.editor.open_file(&local_shared);
    let local_i = app.editor.find_tab_by_path(&local_shared).unwrap();
    app.editor.tabs[local_i].content =
        "module shared(output [7:0] y); assign y = 8'hBA; /* WRONG_PROJECT_LOCAL */ endmodule\n".into();
    app.editor.tabs[local_i].dirty = true;

    app.open_project_in_virtual_fpga();
    let deps = app.virtual_fpga.test_dep_snapshots();
    assert!(
        deps.values().any(|s| s.contains("EXT_VAL"))
            && !deps.values().any(|s| s.contains("WRONG_PROJECT_LOCAL")),
        "../common/shared.v must NEVER grab unrelated dirty project/common/shared.v: {deps:?}"
    );

    // Now ALSO dirty `../common/shared.v` itself and confirm canonical matching picks ITS dirty text!
    let ext_i = app.editor.find_tab_by_path(&ext_shared).unwrap();
    app.editor.tabs[ext_i].content =
        "`include \"ext_defs.vh\"\nmodule shared(output [7:0] y); assign y = 8'h77; /* RIGHT_EXT_DIRTY */ endmodule\n".into();
    app.editor.tabs[ext_i].dirty = true;
    app.open_project_in_virtual_fpga();
    let deps2 = app.virtual_fpga.test_dep_snapshots();
    assert!(
        deps2.values().any(|s| s.contains("RIGHT_EXT_DIRTY"))
            && !deps2.values().any(|s| s.contains("WRONG_PROJECT_LOCAL")),
        "canonical matching must pick dirty ../common/shared.v exclusively: {deps2:?}"
    );

    // Post-preload disk drift test: overwrite clean `rom.hex`, `data.bin`, `rtl/defs.vh`, and
    // `../common/ext_defs.vh` on disk AFTER preload!
    fs::write(&rom_hex, "00\n").unwrap();
    fs::write(&rom_bin, [0x00u8; 4]).unwrap();
    fs::write(&nested_hdr, "`define NESTED_VAL 8'hFF\n").unwrap();
    fs::write(&ext_hdr, "`define EXT_VAL 8'hFF\n").unwrap();

    let stage_dir = scratch.0.join("isolated_stage");
    fs::create_dir_all(&stage_dir).unwrap();
    let include_dirs = app.virtual_fpga.test_stage_into(&stage_dir).unwrap();

    // Every `-I` include directory MUST stay strictly inside `stage_dir` (ZERO live project/ext dirs)!
    let canon_stage = fs::canonicalize(&stage_dir).unwrap();
    for inc in &include_dirs {
        assert!(
            inc.starts_with(&stage_dir)
                || fs::canonicalize(inc).is_ok_and(|c| c.starts_with(&canon_stage)),
            "isolated Virtual FPGA session must not pass live include dir: {}",
            inc.display()
        );
    }
    assert_eq!(
        fs::read_to_string(stage_dir.join("rom.hex")).unwrap(),
        "A5\n",
        "staged rom.hex must retain preload-time clean snapshot"
    );
    assert_eq!(
        fs::read(stage_dir.join("data.bin")).unwrap(),
        vec![0xDEu8, 0xAD, 0xBE, 0xEF],
        "staged data.bin must retain preload-time clean binary snapshot"
    );
    let staged_nested = stage_dir.join("inc").join("proj").join("rtl").join("defs.vh");
    assert!(
        fs::read_to_string(&staged_nested).unwrap().contains("8'h5A"),
        "staged nested rtl/defs.vh must retain preload-time snapshot, not post-preload disk edit"
    );
    assert!(
        include_dirs.iter().any(|d| d.join("defs.vh").is_file()),
        "isolated include dirs must resolve nested `include \"defs.vh\"`: {include_dirs:?}"
    );
    let ext_staged_hdr = include_dirs
        .iter()
        .map(|d| d.join("ext_defs.vh"))
        .find(|p| p.is_file())
        .expect("isolated include dirs must include snapshotted ../common/ext_defs.vh");
    assert!(
        fs::read_to_string(&ext_staged_hdr).unwrap().contains("8'h3C"),
        "staged ../common/ext_defs.vh must retain preload-time snapshot"
    );
}

#[test]
fn min_window_size_renders_studio_pages_and_dialogs_without_clipping() {
    assert_eq!(MIN_WINDOW_SIZE, [880.0, 560.0]);
    fn collect_clipped_rects(
        shape: &egui::Shape,
        clip_rect: egui::Rect,
        out: &mut Vec<(String, egui::Rect, egui::Rect)>,
    ) {
        match shape {
            egui::Shape::Vec(v) => v.iter().for_each(|s| collect_clipped_rects(s, clip_rect, out)),
            egui::Shape::Text(t) => out.push((t.galley.text().to_owned(), t.visual_bounding_rect(), clip_rect)),
            _ => {}
        }
    }

    let scratch = Scratch::new();
    fs::write(
        scratch.0.join("design.cfg"),
        "DEVICE=iCE40UP5K\nPACKAGE=sg48\nTOP=top\nFREQ=12\nBOARD=icebreaker\n",
    )
    .unwrap();
    fs::write(
        scratch.0.join("top.v"),
        "module top(input clk, output [1:0] led); assign led = {clk, ~clk}; endmodule\n",
    )
    .unwrap();
    fs::write(scratch.0.join("top.pcf"), "set_io clk 35\nset_io led[0] 11\n").unwrap();

    let ctx = egui::Context::default();
    theme::install_fonts(&ctx);
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.do_open_project(&scratch.0, &ctx);

    let viewport = egui::Rect::from_min_size(
        egui::Pos2::ZERO,
        Vec2::new(MIN_WINDOW_SIZE[0], MIN_WINDOW_SIZE[1]),
    );
    let run_frame = |app: &mut StudioApp| -> Vec<(String, egui::Rect, egui::Rect)> {
        let mut rects = Vec::new();
        for _ in 0..2 {
            rects.clear();
            let input = egui::RawInput {
                screen_rect: Some(viewport),
                ..Default::default()
            };
            let out = ctx.run(input, |ctx| {
                app.top_bar(ctx);
                app.status_bar(ctx);
                if app.project.is_some() {
                    app.nav(ctx);
                }
                if app.page == Page::Editor && app.project.is_some() && !app.focus_editor {
                    app.editor_side_panels(ctx);
                }
                egui::CentralPanel::default()
                    .frame(egui::Frame::none().fill(pal().bg))
                    .show(ctx, |ui| match app.page {
                        Page::Home => app.page_home(ui, ctx),
                        Page::Editor => app.page_editor(ui, ctx),
                        Page::Constraints => app.page_constraints(ui, ctx),
                        Page::Ip => app.page_ip(ui),
                        Page::System => app.page_system(ui, ctx),
                        Page::Simulation => app.page_simulation(ui, ctx),
                        Page::Analyzer => app.page_analyzer(ui, ctx),
                        Page::Reports => app.page_reports(ui),
                        Page::Timing => app.page_timing(ui, ctx),
                        Page::Chip => app.page_chip(ui, ctx),
                        Page::Program => app.page_program(ui, ctx),
                    });
                app.dialogs(ctx);
            });
            for s in out.shapes {
                collect_clipped_rects(&s.shape, s.clip_rect, &mut rects);
            }
        }
        rects
    };

    let assert_reachable = |rects: &[(String, egui::Rect, egui::Rect)], needle: &str, where_ctx: &str| {
        let found = rects
            .iter()
            .find(|(text, _, _)| text.contains(needle))
            .unwrap_or_else(|| panic!("missing '{needle}' on {where_ctx}"));
        let visible = found.1.intersect(found.2).intersect(viewport);
        assert!(
            visible.is_positive()
                && visible.width() >= found.1.width() - 2.0
                && visible.height() >= found.1.height() - 2.0,
            "control '{needle}' clipped outside clip_rect/880x560 on {where_ctx}: text={:?} clip={:?} visible={:?}",
            found.1,
            found.2,
            visible
        );
    };

    // Assert actionable controls (buttons/tabs) remain unclipped within BOTH clip_rect and 880x560.
    for (page, expected) in [
        (Page::Editor, "Build"),
        (Page::Constraints, "Apply"),
        (Page::Ip, "Memory"),
        (Page::Simulation, "Virtual FPGA"),
        (Page::Reports, "Summary"),
        (Page::Program, "Detect"),
        (Page::Home, "New project"),
    ] {
        app.page = page;
        let rects = run_frame(&mut app);
        assert_reachable(&rects, expected, page.title());
    }

    // Dialog actionable controls also stay reachable inside clip_rect and 880x560.
    app.page = Page::Editor;
    app.new_project.open = true;
    let np_rects = run_frame(&mut app);
    assert_reachable(&np_rects, "New project", "NewProjectWizard");
    app.new_project.open = false;

    app.open_device_picker();
    let dev_rects = run_frame(&mut app);
    assert_reachable(&dev_rects, "Target device", "device_dialog");
    assert_reachable(&dev_rects, "Use device", "device_dialog");
    assert_reachable(&dev_rects, "Cancel", "device_dialog");
    app.show_devices = false;

    app.open_project_in_virtual_fpga();
    let vf_rects = run_frame(&mut app);
    assert_reachable(&vf_rects, "Run", "VirtualFpga");
    assert_reachable(&vf_rects, "Step", "VirtualFpga");
}
