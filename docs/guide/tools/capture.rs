// Compiled by capture.py with the Studio modules and a separate entry point.
use eframe::App as _;

const VIEWS: &[&str] = &[
    "projects", "new-project", "popular-boards", "appearance", "databases", "examples",
    "editor", "commands", "device", "pins", "ip", "ip-library", "diagram", "virtual-board", "simulation", "reports",
    "history", "timing", "chip", "program", "shortcuts",
];

struct Capture {
    app: StudioApp,
    step: usize,
    frames: usize,
    pending: bool,
}

impl Capture {
    fn enter(&mut self, ctx: &egui::Context) {
        let a = &mut self.app;
        a.new_project.open = false;
        a.show_settings = false;
        a.show_examples = false;
        a.show_devices = false;
        a.commands = Default::default();
        a.settings.show_console = false;
        let i = a.examples.iter().position(|e| e.info.name == "fir_ecp5").unwrap();
        match VIEWS[self.step] {
            "projects" => a.refresh_doctor(ctx),
            "new-project" => a.begin_new_project(),
            "popular-boards" => {
                a.begin_new_project();
                a.new_project.show_survey = true;
            }
            "appearance" => a.show_settings = true,
            "databases" => {
                a.show_settings = true;
                a.settings_tab = SettingsTab::Databases;
            }
            "examples" => {
                a.show_examples = true;
                a.examples_sel = Some(i);
            }
            "editor" => {
                a.run_pending(Pending::CopyExample(i), ctx);
                assert!(a.project.is_some());
                a.objective = core::Objective::Balanced;
                a.save_project_cfg();
            }
            "commands" => a.commands.show(),
            "device" => a.open_device_picker(),
            "pins" => a.page = Page::Constraints,
            "ip" => {
                a.page = Page::Ip;
                a.wizards.tab = wizards::WizardTab::Clocking;
            }
            "ip-library" => a.wizards.tab = wizards::WizardTab::Library,
            "diagram" => a.wizards.tab = wizards::WizardTab::Diagram,
            "virtual-board" => {
                a.page = Page::Editor;
                a.virtual_fpga.select(workspace::BOARD_PRESETS.iter().find(|b| b.id == "basys3").copied());
                a.virtual_fpga.open = true;
                a.virtual_fpga.set_running(true);
            }
            "simulation" => {
                a.virtual_fpga.open = false;
                a.start_sim(ctx);
            }
            "reports" => {
                a.page = Page::Reports;
                a.start_build(ctx);
            }
            "history" => a.reports_tab = ReportsTab::History,
            "timing" => a.page = Page::Timing,
            "chip" => a.page = Page::Chip,
            "program" => a.page = Page::Program,
            "shortcuts" => {
                a.page = Page::Editor;
                a.show_help = true;
            }
            _ => unreachable!(),
        }
    }
}

impl eframe::App for Capture {
    fn update(&mut self, ctx: &egui::Context, frame: &mut eframe::Frame) {
        if self.step == VIEWS.len() {
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            return;
        }
        // Ignore desktop input, including the position of the user's pointer.
        let shot = ctx.input_mut(|input| {
            let shot = input.events.iter().find_map(|e| match e {
                egui::Event::Screenshot { image, .. } => Some(image.clone()),
                _ => None,
            });
            input.events.clear();
            input.pointer = Default::default();
            shot
        });
        if let Some(image) = shot {
            let name = VIEWS[self.step];
            let mut bytes = format!("{} {}\n", image.width(), image.height()).into_bytes();
            for pixel in &image.pixels {
                bytes.extend_from_slice(&pixel.to_array()[..3]);
            }
            fs::write(format!("{name}.rgb"), bytes).unwrap();
            println!("{name}");
            self.step += 1;
            self.frames = 0;
            self.pending = false;
            if self.step == VIEWS.len() {
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                return;
            }
        }
        if self.frames == 0 { self.enter(ctx); }
        let a = &mut self.app;
        a.toasts = Default::default();
        a.update(ctx, frame);
        self.frames += 1;
        if VIEWS[self.step] == "virtual-board" && a.virtual_fpga.cycles() >= 13 {
            a.virtual_fpga.set_running(false);
        }
        if a.building || a.sim_running || a.doctor_rx.is_some()
            || (VIEWS[self.step] == "virtual-board" && a.virtual_fpga.cycles() < 13) {
            self.frames = 1;
        } else if self.frames == 2 {
            a.settings.show_console = false;
            if VIEWS[self.step] == "simulation" {
                assert_eq!(a.sim_result, Some(0), "FIR simulation did not succeed");
                a.waveform.fit_all();
            }
            if VIEWS[self.step] == "reports" {
                let r = a.last_report.as_ref().expect("No build result");
                println!("{} {} MHz, check {}, formal {}", r.verdict().label(), r.fmax, r.check_state, r.formal_state);
                assert_eq!(r.verdict(), Verdict::Verified, "FIR checks did not pass");
            }
        } else if self.frames > 15 && !self.pending {
            ctx.send_viewport_cmd(egui::ViewportCommand::Screenshot);
            self.pending = true;
        }
        ctx.request_repaint_after(std::time::Duration::from_millis(25));
    }
}

fn main() -> eframe::Result<()> {
    assert!(Path::new(".guide-capture").exists());
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_title("Studio documentation")
            .with_active(false)
            .with_position([12.0, 12.0])
            .with_inner_size([1440.0, 900.0]),
        persist_window: false,
        ..Default::default()
    };
    eframe::run_native("LogicRook documentation", options, Box::new(|cc| {
        let settings = StudioSettings { projects_dir: "Projects".into(), ..Default::default() };
        let mut app = StudioApp::with_settings(&cc.egui_ctx, settings);
        assert!(app.db.bundled_share.is_some(), "Native toolchain missing");
        app.examples = start::examples(Path::new("."));
        Ok(Box::new(Capture { app, step: 0, frames: 0, pending: false }))
    }))
}
