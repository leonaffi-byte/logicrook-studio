// SPDX-License-Identifier: MPL-2.0
use super::*;
use crate::connection::{SessionState, Target};
use crate::scope_ui::{format_trigger, parse_trigger, Analyzer};
use fpgaflow_studio::scope::client::Event;
use fpgaflow_studio::scope::protocol::{Capture, Identity};
use fpgaflow_studio::scope::settings::{ScopeMap, Settings};
use fpgaflow_studio::scope::signals::{Design, Signal};
use fpgaflow_studio::system::{Board, RunState, SystemEvent};

#[test]
fn trigger_text() {
    let parse = |text: &str, width| parse_trigger(text, width).unwrap();
    assert_eq!(parse("0x4x", 7), "100xxxx");
    assert_eq!(parse("0b1x0", 7), "xxxx1x0");
    assert_eq!(parse("", 7), "xxxxxxx");
    // A complete number is compared as a number.
    assert_eq!(parse("0x5", 7), "0000101");
    assert_eq!(parse(" 5 ", 7), "0000101");
    assert_eq!(parse("0b101", 4), "0101");
    assert_eq!(parse("0xxF", 8), "xxxx1111");
    assert_eq!(parse("0xFFFF_FFFF", 32), "1".repeat(32));
    assert!(parse_trigger("0x80", 7).unwrap_err().contains("7 bits"));
    assert!(parse_trigger("128", 7).unwrap_err().contains("7 bits"));
    for bad in ["0x", "0b2", "q", "0x4g", "-1", "0b", "99999999999999999999"] {
        assert!(parse_trigger(bad, 7).is_err(), "{bad}");
    }
    for letters in ["100xxxx", "xxxx1x0", "xxxxxxx", "0000101", "1", "0", "x1x", "xxxx0000"] {
        assert_eq!(parse(&format_trigger(letters), letters.len() as u32), letters);
    }
    assert_eq!(format_trigger("100xxxx"), "0x4x");
    assert_eq!(format_trigger("xxxxxxx"), "");
}

fn signal(name: &str, msb: i64, lsb: i64) -> Signal {
    let width = msb.abs_diff(lsb) as u32 + 1;
    serde_json::from_value::<serde_json::Value>(serde_json::json!({ "modules": { "t": {
        "attributes": { "top": "1" },
        "ports": { "clk": { "direction": "input", "bits": [2] } },
        "cells": {},
        "netnames": {
            "clk": { "hide_name": 0, "bits": [2], "attributes": {} },
            name: { "hide_name": 0, "bits": (10..10 + width).collect::<Vec<_>>(), "offset": msb.min(lsb),
                    "upto": u8::from(msb < lsb), "attributes": {} },
        },
    } } })).map(|json| fpgaflow_studio::scope::signals::parse_design(&json, false).unwrap().find(name).unwrap().clone()).unwrap()
}

#[test]
fn probe_limit() {
    let mut a = Analyzer::default();
    assert_eq!(a.count(), "0 of 32");
    assert!(a.add(&signal("a", 19, 0)));
    // Only the low bits of a wide signal fit.
    assert!(a.add(&signal("core.b", 4, 23)));
    assert_eq!((a.settings.probes[1].msb, a.settings.probes[1].lsb), (12, 23));
    assert_eq!(a.count(), "32 of 32");
    assert!(!a.add(&signal("c", 0, 0)));
    assert_eq!(a.settings.probes.len(), 2);
    a.set_range(0, 20, 0);
    assert_eq!(a.count(), "32 of 32");
    a.remove(0);
    assert_eq!(a.count(), "12 of 32");
    // The trigger follows the width.
    assert!(a.add(&signal("a", 7, 0)));
    a.set_trigger(1, "0xf0");
    assert_eq!(a.settings.probes[1].trigger, "11110000");
    a.set_range(1, 3, 0);
    assert_eq!(a.settings.probes[1].trigger.len(), 4);
    a.settings.validate().unwrap();
}

fn design(count: usize) -> Design {
    let names: serde_json::Map<String, serde_json::Value> = (0..count).map(|i| {
        let scope = ["", "core.", "core.alu.", "a_rather_long_instance_name.with_another_level."][i % 4];
        (format!("{scope}signal_{i:03}"), serde_json::json!({ "hide_name": 0, "bits": [10 + 2 * i, 11 + 2 * i], "attributes": { "src": "demo.v:7" } }))
    }).chain([("clk".to_string(), serde_json::json!({ "hide_name": 0, "bits": [2], "attributes": {} }))]).collect();
    let json = serde_json::json!({ "modules": { "demo": {
        "attributes": { "top": "1" },
        "ports": { "clk": { "direction": "input", "bits": [2] } },
        "cells": {}, "netnames": names,
    } } });
    fpgaflow_studio::scope::signals::parse_design(&json, false).unwrap()
}

fn settings() -> Settings {
    serde_json::from_str(r#"{"version":1,"board":"ice40hx8k","clock":"clk","clock_hz":12000000,"depth":256,"pre":16,
        "probes":[{"name":"core.signal_001","msb":1,"lsb":0,"trigger":"1x"},{"name":"go","msb":0,"lsb":0,"trigger":"r"}]}"#).unwrap()
}

/// An app with a project and settings. Nothing in it starts a tool.
fn app(ctx: &egui::Context, dir: &Path) -> StudioApp {
    let mut app = StudioApp::with_settings(ctx, StudioSettings::default());
    app.project = Some(Project { dir: dir.into(), name: "demo".into(), files: vec![], explorer: explorer::FileList::default() });
    app.page = Page::Analyzer;
    settings().save(dir).unwrap();
    app.analyzer.open(dir);
    app.analyzer.set_design(design(12));
    app
}

fn connect(app: &mut StudioApp, map: Option<ScopeMap>) -> mpsc::Sender<Event> {
    let (commands, _) = mpsc::channel();
    let (events, rx) = mpsc::channel();
    app.connection.attach(commands, rx);
    let map_hash = map.as_ref().map(ScopeMap::hash).unwrap_or_default();
    events.send(Event::Connected(Identity { width: 3, depth: 256, period_ps: 83_333, hash: map_hash }, map)).unwrap();
    app.poll_analyzer(&egui::Context::default());
    events
}

fn draw(app: &mut StudioApp, ctx: &egui::Context, size: Vec2, events: Vec<egui::Event>) -> Vec<(String, egui::Rect)> {
    draw_page(app, ctx, size, events, |app, ui, ctx| app.page_analyzer(ui, ctx))
}

/// Draws one page and returns its texts and their places.
pub(super) fn draw_page(
    app: &mut StudioApp, ctx: &egui::Context, size: Vec2, events: Vec<egui::Event>,
    page: impl Fn(&mut StudioApp, &mut egui::Ui, &egui::Context),
) -> Vec<(String, egui::Rect)> {
    draw_frame(ctx, size, events, |ctx| {
        egui::CentralPanel::default().show(ctx, |ui| page(app, ui, ctx));
    })
}

/// Draws one frame and returns its texts with their places.
pub(super) fn draw_frame(
    ctx: &egui::Context, size: Vec2, events: Vec<egui::Event>, draw: impl FnMut(&egui::Context),
) -> Vec<(String, egui::Rect)> {
    let input = egui::RawInput { screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, size)), events, ..Default::default() };
    let mut found = Vec::new();
    fn collect(shape: &egui::Shape, found: &mut Vec<(String, egui::Rect)>) {
        match shape {
            egui::Shape::Text(t) if !t.galley.text().is_empty() => found.push((t.galley.text().to_owned(), t.visual_bounding_rect())),
            egui::Shape::Vec(v) => v.iter().for_each(|s| collect(s, found)),
            _ => {}
        }
    }
    let frame = ctx.run(input, draw);
    for s in &frame.shapes {
        collect(&s.shape, &mut found);
    }
    found
}

pub(super) fn shows(labels: &[(String, egui::Rect)], text: &str) -> bool {
    labels.iter().any(|(s, _)| s.contains(text))
}

#[test]
fn page_renders() {
    for mode in [ThemeMode::Dark, ThemeMode::Light] {
        for size in [Vec2::new(900.0, 600.0), Vec2::new(1600.0, 900.0)] {
            let scratch = Scratch::new();
            let ctx = egui::Context::default();
            let check = |app: &mut StudioApp, texts: &[&str]| {
                draw(app, &ctx, size, vec![]);
                let labels = draw(app, &ctx, size, vec![]);
                for text in texts {
                    assert!(shows(&labels, text), "no {text:?} at {size:?} in {labels:?}");
                }
                for (text, area) in &labels {
                    assert!(area.left() >= 0.0 && area.right() <= size.x + 1.0, "{text:?} leaves the page at {area:?}");
                }
            };
            let mut empty = StudioApp::with_settings(&ctx, StudioSettings::default());
            theme::apply(&ctx, mode, 1.0);
            check(&mut empty, &["Open a project"]);

            let mut fresh = app(&ctx, &scratch.0);
            theme::apply(&ctx, mode, 1.0);
            fs::remove_file(scratch.0.join("scope.json")).unwrap();
            fresh.analyzer.open(&scratch.0);
            fresh.analyzer.set_design(design(0));
            check(&mut fresh, &["0 of 32", "Choose signals on the left", "Connect"]);

            let mut app = app(&ctx, &scratch.0);
            theme::apply(&ctx, mode, 1.0);
            app.analyzer.set_design(design(500));
            check(&mut app, &["3 of 32", "core.signal_001", "Debug build", "Arm", "signal_000"]);

            let map = settings().map("demo");
            let events = connect(&mut app, Some(map));
            check(&mut app, &["Connected"]);
            app.connection.set_state(SessionState::Waiting);
            check(&mut app, &["Waiting for the trigger"]);
            events.send(Event::Failed("No response. Check the port, the capture clock and its frequency.".into())).unwrap();
            drop(events);
            app.poll_analyzer(&ctx);
            check(&mut app, &["No response", "Connect"]);
        }
    }
}

#[test]
fn stale_probe_state() {
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = app(&ctx, &scratch.0);
    app.connection.target = Target::Serial("COM9".into());
    let _events = connect(&mut app, Some(settings().map("demo")));
    assert_eq!(app.analyzer.blocked(&app.connection), None);
    // The trigger belongs to the run, not to the image.
    app.analyzer.set_trigger(0, "0b01");
    assert_eq!(app.analyzer.blocked(&app.connection), None);
    let extra = app.analyzer.design().unwrap().find("signal_004").unwrap().clone();
    app.analyzer.add(&extra);
    assert_eq!(app.analyzer.blocked(&app.connection).unwrap(), "Make a debug build to use the new probes. Load it, then connect again.");
    let size = Vec2::new(1200.0, 800.0);
    draw(&mut app, &ctx, size, vec![]);
    let labels = draw(&mut app, &ctx, size, vec![]);
    assert!(shows(&labels, "Make a debug build to use the new probes"));
    assert!(shows(&labels, "not been tested on a physical board"));
    let pos = labels.iter().find(|(s, _)| s.ends_with("Arm")).unwrap().1.center();
    let click = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE };
    draw(&mut app, &ctx, size, vec![egui::Event::PointerMoved(pos), click(true)]);
    draw(&mut app, &ctx, size, vec![click(false)]);
    assert_eq!(app.connection.state(), Some(SessionState::Idle));

    // An image of another project has no names.
    drop(_events);
    let _events = connect(&mut app, None);
    assert!(app.analyzer.blocked(&app.connection).unwrap().contains("not built from this project"));
}

#[test]
fn edits_are_saved_for_the_command_line() {
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = app(&ctx, &scratch.0);
    draw(&mut app, &ctx, Vec2::new(1200.0, 800.0), vec![]);
    assert_eq!(Settings::load(&scratch.0).unwrap(), settings());
    app.analyzer.set_trigger(0, "0b01");
    draw(&mut app, &ctx, Vec2::new(1200.0, 800.0), vec![]);
    assert_eq!(Settings::load(&scratch.0).unwrap().probes[0].trigger, "01");
    // A file that Studio cannot read stays as it is.
    fs::write(scratch.0.join("scope.json"), "{ my notes").unwrap();
    app.analyzer.open(&scratch.0);
    app.analyzer.set_design(design(12));
    let extra = app.analyzer.design().unwrap().find("signal_004").unwrap().clone();
    app.analyzer.add(&extra);
    let labels = draw(&mut app, &ctx, Vec2::new(1200.0, 800.0), vec![]);
    assert!(shows(&labels, "scope.json"), "{labels:?}");
    assert_eq!(fs::read_to_string(scratch.0.join("scope.json")).unwrap(), "{ my notes");
}

#[test]
fn uart_conflict_is_one_click() {
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = app(&ctx, &scratch.0);
    let size = Vec2::new(1200.0, 800.0);
    app.analyzer.start_build();
    app.analyzer.build_log("Error: The analyzer needs pins that the design uses: uart_tx on pin B12. Let the analyzer take over the design's UART (take_uart), or choose other UART pins.");
    app.analyzer.finish_build(core::EXIT_REFUSED, None);
    let labels = draw(&mut app, &ctx, size, vec![]);
    assert!(shows(&labels, "Let the analyzer use the UART") && shows(&labels, "uart_tx on pin B12"), "{labels:?}");
    // Another refusal has no such button.
    app.analyzer.start_build();
    app.analyzer.build_log("Error: The debug image needs 32 block RAMs.");
    app.analyzer.finish_build(core::EXIT_REFUSED, None);
    let labels = draw(&mut app, &ctx, size, vec![]);
    assert!(!shows(&labels, "Let the analyzer use the UART") && shows(&labels, "32 block RAMs"));
}

#[test]
fn recapture_keeps_view() {
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = app(&ctx, &scratch.0);
    let map = settings().map("demo");
    let events = connect(&mut app, Some(map.clone()));
    let capture = |app: &mut StudioApp, value: u32| {
        events.send(Event::Captured(Capture { map: map.clone(), trigger: 16, forced: false, samples: vec![value; 256] })).unwrap();
        app.poll_analyzer(&ctx);
        draw(app, &ctx, Vec2::new(1200.0, 800.0), vec![]);
    };
    capture(&mut app, 1);
    assert_eq!(app.connection.state(), Some(SessionState::Idle));
    let viewer = &mut app.analyzer.viewer;
    let shown = vec![viewer.visible_indices[1]];
    viewer.visible_indices = shown.clone();
    viewer.zoom(0.25, 0.5);
    let view = (viewer.view_start, viewer.view_span);
    assert!(view.0 > 0.0);
    capture(&mut app, 2);
    let viewer = &app.analyzer.viewer;
    assert_eq!((viewer.view_start, viewer.view_span), view);
    assert_eq!(viewer.visible_indices, shown);
    let data = viewer.data.as_ref().unwrap();
    assert_eq!(data.value_at(shown[0], 0), "10");
    // Every capture stays in the project.
    let saved = fs::read_dir(scratch.0.join(".scope/captures")).unwrap().count();
    assert_eq!(saved, 2);
}

#[test]
fn a_system_without_an_analyzer_is_explained() {
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = app(&ctx, &scratch.0);
    let (commands, _inbox) = mpsc::channel();
    let (events, rx) = mpsc::channel();
    app.connection.attach(commands, rx);
    let board = Board { memory_kb: 8, clock_hz: 12_000_000, interface: [0; 8], sources: [0; 8], state: RunState::Running };
    app.connection.target = Target::Serial("COM9".into());
    events.send(Event::System(SystemEvent::Connected(board))).unwrap();
    app.poll_analyzer(&ctx);
    assert_eq!(app.connection.state(), Some(SessionState::Idle));
    assert!(shows(&draw(&mut app, &ctx, Vec2::new(1200.0, 800.0), vec![]), "has no analyzer"));
}

/// The complete flow of the page, through its own buttons.
#[test]
#[ignore = "requires the native toolchain and Icarus"]
fn riscv_session_on_the_virtual_board() {
    let scratch = Scratch::new();
    let board = workspace::BOARD_PRESETS.iter().find(|b| b.id == "ice40hx8k").unwrap();
    for (name, text) in workspace::processor_project(board, "cpu_lab").unwrap() {
        fs::write(scratch.0.join(name), text).unwrap();
    }
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.reset_project_views();
    app.load_target(&scratch.0);
    app.project = Some(Project { dir: scratch.0.clone(), name: "cpu_lab".into(), files: vec![], explorer: explorer::FileList::default() });
    app.analyzer.open(&scratch.0);
    app.page = Page::Analyzer;

    let size = Vec2::new(1400.0, 900.0);
    let wait = |app: &mut StudioApp, text: &str| {
        let start = Instant::now();
        loop {
            app.poll_analyzer(&ctx);
            let labels = draw(app, &ctx, size, vec![]);
            if let Some((_, area)) = labels.iter().find(|(s, _)| s.contains(text)) {
                return area.center();
            }
            assert!(start.elapsed().as_secs() < 120, "no {text:?} in {labels:?}");
            std::thread::sleep(std::time::Duration::from_millis(1));
        }
    };
    let press = |app: &mut StudioApp, text: &str| {
        let pos = wait(app, text);
        let click = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE };
        draw(app, &ctx, size, vec![egui::Event::PointerMoved(pos), click(true)]);
        draw(app, &ctx, size, vec![click(false)]);
    };
    wait(&mut app, "Search signals");
    while app.analyzer.design().is_none() {
        app.poll_analyzer(&ctx);
        draw(&mut app, &ctx, size, vec![]);
    }
    assert_eq!(app.analyzer.settings.clock, "clk");
    app.analyzer.settings.board = Some(board.id.into());
    let design = app.analyzer.design().unwrap().clone();
    app.analyzer.set_design(design.clone());
    assert_eq!(app.analyzer.settings.clock_hz, 12_000_000);
    for name in ["core.cpu_state", "core.mem_valid"] {
        assert!(app.analyzer.add(design.find(name).unwrap()));
    }
    app.analyzer.settings.depth = 256;
    app.analyzer.settings.pre = 16;

    for (code, edge) in [("r", (b"0", b"1")), ("f", (b"1", b"0"))] {
        let last = app.analyzer.settings.probes.len() - 1;
        app.analyzer.set_trigger(last, code);
        if code == "r" {
            press(&mut app, "Connect");
        }
        wait(&mut app, if code == "r" { "The probes match" } else { "Captured 256" });
        press(&mut app, "Arm");
        wait(&mut app, "Captured 256");
        let data = app.analyzer.viewer.data.as_ref().unwrap();
        let signal = data.signals.iter().position(|s| s.short_name == "mem_valid").unwrap();
        assert_eq!(data.value_at(signal, 15 * 83_333).as_bytes(), edge.0);
        assert_eq!(data.value_at(signal, 16 * 83_333).as_bytes(), edge.1);
    }
    press(&mut app, "Disconnect");
    app.poll_analyzer(&ctx);
    wait(&mut app, "Not connected");
    assert_eq!(app.connection.state(), None);
}

#[test]
fn debug_images_are_marked() {
    let scratch = Scratch::new();
    let ctx = egui::Context::default();
    let mut app = app(&ctx, &scratch.0);
    fs::write(scratch.0.join("design.bin"), "image").unwrap();
    let report = |scope| BuildReport { build_ok: true, scope, out_dir: scratch.0.clone(), ..Default::default() };
    app.last_report = Some(report(None));
    assert_eq!(app.build_name(), "demo");
    app.last_report = Some(report(Some(Default::default())));
    assert_eq!(app.build_name(), "demo with live analyzer");
    let input = || egui::RawInput { screen_rect: Some(egui::Rect::from_min_size(egui::Pos2::ZERO, Vec2::new(1200.0, 900.0))), ..Default::default() };
    let text = |frame: egui::FullOutput| frame.shapes.iter().filter_map(|s| match &s.shape {
        egui::Shape::Text(t) => Some(t.galley.text().to_owned() + "\n"),
        _ => None,
    }).collect::<String>();
    let show = |app: &mut StudioApp, program: bool| text(ctx.run(input(), |ctx| {
        egui::CentralPanel::default().show(ctx, |ui| if program { app.page_program(ui, ctx) } else { app.report_summary(ui) });
    }));
    for program in [false, true] {
        show(&mut app, program);
        let shown = show(&mut app, program);
        assert!(shown.contains("live analyzer"), "{shown}");
    }
}
