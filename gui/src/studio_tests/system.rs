// SPDX-License-Identifier: MPL-2.0
use super::analyzer::{draw_frame, draw_page, shows};
use super::*;
use crate::connection::{SessionState, Target};
use fpgaflow_studio::scope::client::{Command, Event};
use fpgaflow_studio::scope::protocol::Identity;
use fpgaflow_studio::system::{
    self, Access, Board, CompileError, Hex, Image, Kind, Message, Register, RunState, System, SystemCommand, SystemEvent, BUILD_FIRST,
};

const WIDE: Vec2 = Vec2::new(1600.0, 900.0);
type Labels = Vec<(String, egui::Rect)>;

fn preset(id: &str) -> &'static workspace::BoardPreset {
    workspace::BOARD_PRESETS.iter().find(|b| b.id == id).unwrap()
}

/// An app with the project in `dir` open.
fn open(ctx: &egui::Context, dir: &Path) -> StudioApp {
    let mut app = StudioApp::with_settings(ctx, StudioSettings::default());
    app.load_target(dir);
    app.project = Some(Project { dir: dir.into(), name: "demo".into(), files: vec![], explorer: explorer::FileList::default() });
    app.rescan_files();
    app.open_system(dir);
    app.page = Page::System;
    app
}

fn create(dir: &Path, example: bool) {
    workspace::write_files(dir, &system::new_project(preset("ice40hx8k"), "demo", example).unwrap()).unwrap();
}

fn draw(app: &mut StudioApp, ctx: &egui::Context, size: Vec2, events: Vec<egui::Event>) -> Labels {
    draw_page(app, ctx, size, events, |app, ui, ctx| {
        app.page_system(ui, ctx);
        app.system_dialogs(ctx);
    })
}

/// Draws until the page has nothing left to do, and returns what it shows then.
fn settle(app: &mut StudioApp, ctx: &egui::Context) -> Labels {
    let start = Instant::now();
    loop {
        draw(app, ctx, WIDE, vec![]);
        app.poll_system(ctx);
        if app.system.idle() {
            draw(app, ctx, WIDE, vec![]);
            return draw(app, ctx, WIDE, vec![]);
        }
        assert!(start.elapsed().as_secs() < 60, "the page is still busy");
        std::thread::sleep(std::time::Duration::from_millis(2));
    }
}

/// Reads the files again, as the page does each second.
fn refresh(app: &mut StudioApp, ctx: &egui::Context) -> Labels {
    app.system.changed_on_disk();
    settle(app, ctx)
}

fn press(app: &mut StudioApp, ctx: &egui::Context, labels: &Labels, text: &str) -> Labels {
    let pos = labels.iter().rev().find(|(s, _)| s.contains(text)).unwrap_or_else(|| panic!("no {text:?} in {labels:?}")).1.center();
    let click = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE };
    draw(app, ctx, WIDE, vec![egui::Event::PointerMoved(pos), click(true)]);
    draw(app, ctx, WIDE, vec![click(false)]);
    settle(app, ctx)
}

/// What the board of this project would say.
fn board(dir: &Path) -> Board {
    let s = System::load(dir).unwrap();
    Board {
        memory_kb: s.memory_kb, clock_hz: 12_000_000, interface: s.interface_hash(),
        sources: system::source_hash(dir).unwrap(), state: RunState::Running,
    }
}

fn connect(app: &mut StudioApp, ctx: &egui::Context, events: Vec<Event>) -> (mpsc::Receiver<Command>, mpsc::Sender<Event>) {
    let (commands, inbox) = mpsc::channel();
    let (tx, rx) = mpsc::channel();
    app.connection.attach(commands, rx);
    for event in events {
        tx.send(event).unwrap();
    }
    app.poll_connection(ctx);
    (inbox, tx)
}

fn say(app: &mut StudioApp, ctx: &egui::Context, tx: &mpsc::Sender<Event>, event: SystemEvent) {
    tx.send(Event::System(event)).unwrap();
    app.poll_connection(ctx);
}

#[test]
fn page_renders() {
    for mode in [ThemeMode::Dark, ThemeMode::Light] {
        for size in [Vec2::new(900.0, 600.0), WIDE] {
            let scratch = Scratch::new();
            let dir = &scratch.0;
            let ctx = egui::Context::default();
            let check = |app: &mut StudioApp, texts: &[&str]| {
                settle(app, &ctx);
                draw(app, &ctx, size, vec![]);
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

            fs::write(dir.join("design.cfg"), "DEVICE=iCE40HX8K\nPACKAGE=ct256\n").unwrap();
            let mut app = open(&ctx, dir);
            theme::apply(&ctx, mode, 1.0);
            check(&mut app, &["Add a system to this project"]);

            create(dir, false);
            let good = fs::read_to_string(dir.join("system.json")).unwrap();
            fs::write(dir.join("system.json"), "{ my notes").unwrap();
            app.open_system(dir);
            check(&mut app, &["system.json", "Replace"]);

            fs::write(dir.join("system.json"), good).unwrap();
            let mut s = System::load(dir).unwrap();
            for i in 2..=15 {
                let kind = if i % 2 == 0 { Kind::Pwm { channels: 8, bits: 16 } } else { Kind::Gpio { width: 32 } };
                s.add(&format!("a_peripheral_with_a_long_name_{i:02}"), kind).unwrap();
            }
            s.save(dir).unwrap();
            app.open_system(dir);
            app.system.set_compiler(Err("No C compiler for RISC-V was found.\nInstall LLVM.".into()));
            check(&mut app, &["Compile", "Load", "Build FPGA", "Hardware", "0x10000000", "0x10001000", "Not connected"]);
            app.system.set_compiler(Err("No C compiler for RISC-V was found.\nInstall LLVM.".into()));
            assert!(app.system.draft.as_ref().unwrap().peripherals.len() == 15);

            let (_inbox, events) = connect(&mut app, &ctx, vec![Event::System(SystemEvent::Connected(board(dir)))]);
            say(&mut app, &ctx, &events, SystemEvent::State(RunState::Running));
            say(&mut app, &ctx, &events, SystemEvent::Text(b"Fade speed 4\r\n".to_vec()));
            check(&mut app, &["running", "Fade speed 4", "Stop"]);
            say(&mut app, &ctx, &events, SystemEvent::Loading { sent: 256, total: 1204 });
            check(&mut app, &["256 of 1,204 bytes"]);
            say(&mut app, &ctx, &events, SystemEvent::State(RunState::Fault(0x1000_3010)));
            check(&mut app, &["0x10003010"]);
            drop(events);
            app.poll_connection(&ctx);
            check(&mut app, &["connection was closed"]);
        }
    }
}

/// The smallest window that has the sidebar with names.
#[test]
fn small_window_has_no_overlap() {
    let scratch = Scratch::new();
    create(&scratch.0, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, &scratch.0);
    settle(&mut app, &ctx);
    let mut labels = Labels::new();
    for _ in 0..3 {
        labels = draw_frame(&ctx, Vec2::new(1100.0, 700.0), vec![], |ctx| {
            app.top_bar(ctx);
            app.status_bar(ctx);
            app.nav(ctx);
            egui::CentralPanel::default().frame(egui::Frame::none()).show(ctx, |ui| app.page_system(ui, ctx));
        });
    }
    let area = |text: &str| labels.iter().rev().find(|(s, _)| s == text).unwrap_or_else(|| panic!("no {text:?} in {labels:?}")).1;
    assert!(area("Fast shifts").bottom() < area("8 KB").top(), "{labels:?}");
    assert!(area(Page::Program.icon()).bottom() < area(icon::SIDEBAR).top(), "{labels:?}");
}

#[test]
fn a_system_project_opens_on_its_page() {
    let scratch = Scratch::new();
    create(&scratch.0, true);
    let ctx = egui::Context::default();
    let mut app = StudioApp::with_settings(&ctx, StudioSettings::default());
    app.do_open_project(&scratch.0, &ctx);
    assert_eq!(app.page, Page::System);
    fs::remove_file(scratch.0.join("system.json")).unwrap();
    app.do_open_project(&scratch.0, &ctx);
    assert_eq!(app.page, Page::Editor);
}

#[test]
fn missing_compiler_says_what_to_install() {
    let scratch = Scratch::new();
    create(&scratch.0, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, &scratch.0);
    settle(&mut app, &ctx);
    app.system.set_compiler(Err("No C compiler for RISC-V was found.\nInstall LLVM.".into()));
    let labels = draw(&mut app, &ctx, WIDE, vec![]);
    assert!(shows(&labels, "Install LLVM"), "{labels:?}");
}

#[test]
fn a_project_gets_a_system_only_without_a_top() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    let ctx = egui::Context::default();
    fs::write(dir.join("design.cfg"), "DEVICE=iCE40HX8K\nPACKAGE=ct256\nTOP=blinky\n").unwrap();
    fs::write(dir.join("blinky.v"), "module blinky(input wire clk); endmodule\n").unwrap();
    let mut app = open(&ctx, dir);
    let labels = settle(&mut app, &ctx);
    let labels = press(&mut app, &ctx, &labels, "Add a system");
    assert!(shows(&labels, "already has the top module blinky") && !System::exists(dir), "{labels:?}");
    fs::remove_file(dir.join("blinky.v")).unwrap();
    let labels = press(&mut app, &ctx, &labels, "Add a system");
    assert!(shows(&labels, "Hardware") && shows(&labels, "leds"), "{labels:?}");
    assert!(dir.join("blinky.v").is_file());
    assert!(app.project.as_ref().unwrap().files.contains(&dir.join("firmware").join("main.c")));
}

#[test]
fn invalid_file_is_not_replaced() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    fs::write(dir.join("system.json"), "{ my notes").unwrap();
    let mut app = open(&ctx, dir);
    let labels = settle(&mut app, &ctx);
    assert_eq!(fs::read_to_string(dir.join("system.json")).unwrap(), "{ my notes");
    let labels = press(&mut app, &ctx, &labels, "Replace");
    assert!(shows(&labels, "Hardware"), "{labels:?}");
    assert!(System::load(dir).is_ok());
    // Even then the old file is kept.
    assert_eq!(fs::read_to_string(dir.join("system.json.old")).unwrap(), "{ my notes");
}

#[test]
fn a_change_in_the_file_is_noticed() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, false);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    settle(&mut app, &ctx);
    let mut s = System::load(dir).unwrap();
    s.memory_kb = 4;
    s.save(dir).unwrap();
    let labels = refresh(&mut app, &ctx);
    assert_eq!(app.system.draft.as_ref().unwrap().memory_kb, 4);
    // Nothing was generated behind the user's back.
    assert!(shows(&labels, "Generate"), "{labels:?}");
    fs::write(dir.join("system.json"), "{").unwrap();
    assert!(shows(&refresh(&mut app, &ctx), "Replace"));
    s.save(dir).unwrap();
    assert!(shows(&refresh(&mut app, &ctx), "Hardware"));
}

#[test]
fn edited_top_asks() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, false);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    settle(&mut app, &ctx);
    let read = |name: &str| fs::read_to_string(dir.join(name)).unwrap();
    let mine = read("demo.v") + "// mine\n";
    let before = read("system.json");
    for (answer, memory) in [("Cancel", 8), ("Keep my copy", 4), ("Replace", 4)] {
        fs::write(dir.join("demo.v"), &mine).unwrap();
        fs::write(dir.join("system.json"), &before).unwrap();
        refresh(&mut app, &ctx);
        app.system.draft.as_mut().unwrap().memory_kb = 4;
        let labels = settle(&mut app, &ctx);
        assert!(shows(&labels, "demo.v") && shows(&labels, "changed by hand"), "{labels:?}");
        // Nothing changes before the answer.
        assert_eq!((read("demo.v"), read("system.json")), (mine.clone(), before.clone()));
        press(&mut app, &ctx, &labels, answer);
        assert_eq!(System::load(dir).unwrap().memory_kb, memory, "{answer}");
        assert_eq!(app.system.draft.as_ref().unwrap().memory_kb, memory);
        assert_eq!(read("demo.v") == mine, answer == "Cancel");
        assert_eq!(dir.join("demo.v.edited").exists(), answer != "Cancel");
    }
    // The copy is the user's text, and only the first answer made one.
    assert_eq!(read("demo.v.edited"), mine);
    assert!(!dir.join("demo.v.edited2").exists());
    assert!(read("demo.v").contains("1024") || read("demo.v").contains("MEMORY"));
}

#[test]
fn stale_labels() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    let labels = settle(&mut app, &ctx);
    assert!(shows(&labels, "Not built yet"), "{labels:?}");
    app.connection.target = Target::Serial("COM9".into());
    app.last_report = Some(BuildReport { build_ok: true, system: Some(Image::new(dir, false).unwrap()), ..Default::default() });
    let (_inbox, events) = connect(&mut app, &ctx, vec![Event::System(SystemEvent::Connected(board(dir)))]);
    let labels = refresh(&mut app, &ctx);
    assert!(shows(&labels, "Compiled") && shows(&labels, "Holds this program"), "{labels:?}");
    assert_eq!(app.system.load_blocked(&app.connection), None);

    // C: only the program.
    let main = dir.join("firmware/main.c");
    let source = fs::read_to_string(&main).unwrap();
    fs::write(&main, source.clone() + "// more\n").unwrap();
    let labels = refresh(&mut app, &ctx);
    assert!(shows(&labels, "Changed since the last compile") && shows(&labels, "Holds an older program"), "{labels:?}");
    assert_eq!(app.system.load_blocked(&app.connection), None);
    fs::write(&main, &source).unwrap();

    // Typed in the editor and not saved yet: nothing on the page may look current.
    app.editor.open_file(&main);
    let tab = app.editor.active;
    app.editor.tabs[tab].dirty = true;
    let labels = refresh(&mut app, &ctx);
    assert!(shows(&labels, "main.c is not saved") && !shows(&labels, "Holds this program"), "{labels:?}");
    app.editor.tabs[tab].dirty = false;

    // A new name for a register: only the program, because the hardware is the same.
    let registers = |app: &mut StudioApp, change: &dyn Fn(&mut Vec<Register>)| match &mut app.system.draft.as_mut().unwrap().peripherals[0].kind {
        Kind::Custom { registers, .. } => change(registers),
        _ => unreachable!(),
    };
    refresh(&mut app, &ctx);
    registers(&mut app, &|r| r[0].name = "rate".into());
    settle(&mut app, &ctx);
    let labels = refresh(&mut app, &ctx);
    assert_eq!(System::load(dir).unwrap().peripherals[0].kind.registers()[0].name, "rate");
    assert_eq!(app.system.load_blocked(&app.connection), None);
    assert!(!shows(&labels, "Out of date"), "{labels:?}");
    registers(&mut app, &|r| r[0].name = "speed".into());
    settle(&mut app, &ctx);

    // A new register: the hardware too.
    registers(&mut app, &|r| r.push(Register { name: "extra".into(), offset: 0x20, access: Access::ReadWrite }));
    settle(&mut app, &ctx);
    let labels = refresh(&mut app, &ctx);
    assert!(shows(&labels, "Out of date"), "{labels:?}");
    assert_eq!(app.system.load_blocked(&app.connection).as_deref(), Some(BUILD_FIRST));
    assert!(shows(&labels, "Another system. Build and program the FPGA first"), "{labels:?}");
    drop(events);
}

#[test]
fn one_connection() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    app.analyzer.open(dir);
    assert_eq!(app.analyzer.settings.board.as_deref(), Some("ice40hx8k"));
    settle(&mut app, &ctx);
    app.connection.target = Target::Serial("COM9".into());
    let identity = Identity { width: 3, depth: 256, period_ps: 83_333, hash: [0; 8] };
    let (inbox, _events) = connect(&mut app, &ctx, vec![
        Event::Connected(identity, None), Event::System(SystemEvent::Connected(board(dir))), Event::System(SystemEvent::State(RunState::Running)),
    ]);
    assert_eq!(app.connection.state(), Some(SessionState::Idle));
    assert!(app.connection.board().is_some());
    let analyzer = |app: &mut StudioApp| draw_page(app, &ctx, WIDE, vec![], |app, ui, ctx| app.page_analyzer(ui, ctx));
    assert!(shows(&analyzer(&mut app), "Connected"));
    let labels = settle(&mut app, &ctx);
    assert!(shows(&labels, "COM9") && shows(&labels, "Disconnect"), "{labels:?}");
    let labels = press(&mut app, &ctx, &labels, "Disconnect");
    assert!(shows(&labels, "Not connected"), "{labels:?}");
    assert!(shows(&analyzer(&mut app), "Not connected"));
    // The thread that owns the port learns it.
    assert!(matches!(inbox.try_recv(), Err(TryRecvError::Disconnected)));
}

#[test]
fn typed_text_goes_to_the_board() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    settle(&mut app, &ctx);
    let (inbox, events) = connect(&mut app, &ctx, vec![Event::System(SystemEvent::Connected(board(dir))), Event::System(SystemEvent::State(RunState::Running))]);
    let labels = settle(&mut app, &ctx);
    press(&mut app, &ctx, &labels, "Type here");
    draw(&mut app, &ctx, WIDE, vec![egui::Event::Text("+".into())]);
    let enter = |pressed| egui::Event::Key { key: egui::Key::Enter, physical_key: None, pressed, repeat: false, modifiers: egui::Modifiers::NONE };
    draw(&mut app, &ctx, WIDE, vec![enter(true), enter(false)]);
    draw(&mut app, &ctx, WIDE, vec![egui::Event::Text("-".into())]);
    let mut typed = Vec::new();
    while let Ok(Command::System(SystemCommand::Text(text))) = inbox.try_recv() {
        typed.extend(text);
    }
    assert_eq!(typed, b"+\n-");
    // Long output keeps only its end.
    say(&mut app, &ctx, &events, SystemEvent::Text([b"first\n".to_vec(), vec![b'.'; 100_000], "\nčlast\n".into()].concat()));
    assert!(app.connection.console.len() <= 64 * 1024 && app.connection.console.ends_with("\nčlast\n"));
    assert!(!app.connection.console.contains("first"));
}

#[test]
fn restart_and_load_send_a_program() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    settle(&mut app, &ctx);
    let (inbox, events) = connect(&mut app, &ctx, vec![Event::System(SystemEvent::Connected(board(dir))), Event::System(SystemEvent::State(RunState::Running))]);
    let hex = Hex::read(dir).unwrap().unwrap();
    for button in ["Load", "Restart"] {
        let labels = settle(&mut app, &ctx);
        press(&mut app, &ctx, &labels, button);
        assert!(matches!(inbox.try_recv(), Ok(Command::System(SystemCommand::Load(sent))) if sent == hex), "{button}");
        say(&mut app, &ctx, &events, SystemEvent::Loading { sent: 4, total: 8 });
        assert!(app.system.load_blocked(&app.connection).unwrap().contains("loaded"));
        say(&mut app, &ctx, &events, SystemEvent::State(RunState::Running));
        assert!(shows(&settle(&mut app, &ctx), "This program"));
    }
    let labels = settle(&mut app, &ctx);
    press(&mut app, &ctx, &labels, "Stop");
    assert!(matches!(inbox.try_recv(), Ok(Command::System(SystemCommand::Stop))));
}

#[test]
fn compiler_errors_are_listed() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    settle(&mut app, &ctx);
    let message = |line, error, text: &str| Message { file: "firmware/main.c".into(), line, col: 3, error, text: text.into() };
    app.finish_compile(Err(CompileError::Failed(vec![message(7, true, "expected ';'"), message(9, false, "unused variable")])), vec![]);
    assert_eq!(app.editor.diagnostics.len(), 2);
    assert!(app.console_tab == ConsoleTab::Problems);
    let console = |app: &mut StudioApp, events| draw_page(app, &ctx, WIDE, events, |app, _, ctx| app.console(ctx));
    console(&mut app, vec![]);
    let labels = console(&mut app, vec![]);
    let pos = labels.iter().find(|(s, _)| s.contains("expected ';'")).unwrap_or_else(|| panic!("{labels:?}")).1.center();
    let click = |pressed| egui::Event::PointerButton { pos, button: egui::PointerButton::Primary, pressed, modifiers: egui::Modifiers::NONE };
    console(&mut app, vec![egui::Event::PointerMoved(pos), click(true)]);
    console(&mut app, vec![click(false)]);
    let tab = &app.editor.tabs[app.editor.active];
    assert_eq!(tab.path.as_deref(), Some(dir.join("firmware").join("main.c").as_path()));
    assert_eq!((app.page, app.editor.cursor_line), (Page::Editor, 7));

    // The next good compile clears them, and warnings stay visible.
    let hex = Hex::read(dir).unwrap().unwrap();
    app.finish_compile(Ok(hex), vec![message(9, false, "unused variable")]);
    assert_eq!(app.editor.diagnostics.len(), 1);
}

#[test]
fn new_block_starts_from_a_working_file() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, false);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    settle(&mut app, &ctx);
    fs::write(dir.join("taken.v"), "// mine\n").unwrap();
    assert!(app.system.add_starter("taken").unwrap_err().contains("taken.v"));
    assert_eq!(fs::read_to_string(dir.join("taken.v")).unwrap(), "// mine\n");
    assert!(app.system.add_starter("for").unwrap_err().contains("reserved"));
    assert!(!dir.join("for.v").exists());
    app.system.add_starter("meter").unwrap();
    settle(&mut app, &ctx);
    let s = System::load(dir).unwrap();
    assert_eq!(s.peripherals[1].kind.registers(), system::template_registers());
    assert_eq!(fs::read_to_string(dir.join("meter.v")).unwrap(), system::block_template("meter"));
}

#[test]
#[ignore = "requires the native toolchain"]
fn broken_block_keeps_page_usable() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    settle(&mut app, &ctx);
    let fade = dir.join("fade.v");
    let good = fs::read_to_string(&fade).unwrap();
    fs::write(&fade, good.replacen("endmodule", "end module", 1)).unwrap();
    let labels = refresh(&mut app, &ctx);
    assert!(shows(&labels, "fade.v") && app.system.block_error("fade").is_some(), "{labels:?}");
    app.system.draft.as_mut().unwrap().add("fan", Kind::Pwm { channels: 1, bits: 8 }).unwrap();
    let labels = settle(&mut app, &ctx);
    assert!(System::load(dir).unwrap().peripherals.iter().any(|p| p.name == "fan") && shows(&labels, "fan"));
    assert!(!dir.join("ff_system_pwm.v").exists());
    // The waiting files follow when the block is correct again.
    fs::write(&fade, good).unwrap();
    let labels = refresh(&mut app, &ctx);
    assert!(app.system.block_error("fade").is_none());
    press(&mut app, &ctx, &labels, "Generate");
    assert!(dir.join("ff_system_pwm.v").exists());
}

/// Create the example, run it, change the C program and load it, then add a register and use it.
#[test]
#[ignore = "requires the native toolchain, Icarus and a RISC-V compiler"]
fn whole_session_on_the_virtual_board() {
    let scratch = Scratch::new();
    let dir = &scratch.0;
    create(dir, true);
    let ctx = egui::Context::default();
    let mut app = open(&ctx, dir);
    app.settings.riscv_compiler = std::env::var_os("FPGAFLOW_RISCV_CC").and_then(|list| std::env::split_paths(&list).next());
    let wait = |app: &mut StudioApp, what: &str, done: &dyn Fn(&StudioApp) -> bool| {
        let start = Instant::now();
        while !done(app) {
            app.poll_connection(&ctx);
            app.poll_system(&ctx);
            let labels = draw(app, &ctx, WIDE, vec![]);
            assert!(start.elapsed().as_secs() < 120, "no {what} in {labels:?}, console {:?}", app.connection.console);
            std::thread::sleep(std::time::Duration::from_millis(1));
        }
    };
    let labels = settle(&mut app, &ctx);
    press(&mut app, &ctx, &labels, "Connect");
    wait(&mut app, "first text", &|app| app.connection.console.contains("Fade speed 4"));

    // The panel with the LEDs: the speed and the help are those of its own demo.
    app.virtual_fpga.open = true;
    let panel = |app: &mut StudioApp| draw_page(app, &ctx, WIDE, vec![], |app, _, ctx| app.virtual_fpga.show(ctx, &app.root));
    panel(&mut app);
    let labels = panel(&mut app);
    assert!(shows(&labels, "The System page uses the UART") && !shows(&labels, "cycles/s") && !shows(&labels, "Run or step"), "{labels:?}");
    app.virtual_fpga.open = false;

    let main = dir.join("firmware/main.c");
    let edit = |from: &str, to: &str| {
        let text = fs::read_to_string(&main).unwrap();
        assert!(text.contains(from));
        fs::write(&main, text.replace(from, to)).unwrap();
    };
    edit("Fade speed ", "New speed ");
    let labels = refresh(&mut app, &ctx);
    press(&mut app, &ctx, &labels, "Load");
    wait(&mut app, "text of the loaded program", &|app| app.connection.console.contains("New speed 4"));

    // A register of the block.
    let fade = dir.join("fade.v");
    let text = fs::read_to_string(&fade).unwrap();
    fs::write(&fade, text.replacen("default:", "5: wb_dat_r <= 32'd1234;\n            default:", 1)).unwrap();
    match &mut app.system.draft.as_mut().unwrap().peripherals[0].kind {
        Kind::Custom { registers, .. } => registers.push(Register { name: "magic".into(), offset: 20, access: Access::Read }),
        _ => unreachable!(),
    }
    settle(&mut app, &ctx);
    assert!(app.system.load_blocked(&app.connection).is_some(), "the board has the old system");
    edit("    show(speed);\n    print(\". ", "    print_dec(FADE_MAGIC);\n    show(speed);\n    print(\". ");
    let labels = refresh(&mut app, &ctx);
    let labels = press(&mut app, &ctx, &labels, "Disconnect");
    press(&mut app, &ctx, &labels, "Connect");
    wait(&mut app, "the value of the new register", &|app| app.connection.console.contains("1234New speed 4"));
}
