// SPDX-License-Identifier: MPL-2.0
use fpgaflow_studio::{core::*, engine};
use std::{
    path::Path,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc,
    },
};

#[test]
#[ignore = "requires the native iCE40 database, synthesis, routing and verification tools"]
fn cancellation_and_pack_failure_override_parallel_verification() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
    let devices = read_devices(root);
    for cancel_at_pack in [true, false] {
        let req = BuildRequest {
            force_rebuild: true,
            root: root.into(),
            wsl_distro: None,
            design_dir: Some(root.join("designs/acc8_hx1k")),
            custom_files: vec![],
            device: "hx1k".into(),
            package: "tq144".into(),
            top: "acc8".into(),
            freq: 100.0,
            objective: Default::default(),
            effort: "default".into(),
            seeds: 1,
            route_top: None,
            sim: "auto".into(),
            auto_pins: false,
            allow_unconstrained: false,
            no_check: false,
            no_formal: false,
            scope: None, ..Default::default()
        };
        let mut tc = engine::NativeToolchain::detect(root).unwrap();
        if !cancel_at_pack {
            tc.pack_ice40 = Some(root.join("missing-packer-for-test"));
        }
        let cancel = Arc::new(AtomicBool::new(false));
        let (tx, rx) = mpsc::channel();
        std::thread::scope(|scope| {
            let flag = cancel.clone();
            let rows = &devices;
            scope.spawn(move || {
                engine::run_native_build(&tc, rows, req, tx, || {}, flag, Arc::default())
            });
            let mut log = Vec::new();
            let mut pack = false;
            loop {
                match rx.recv().unwrap() {
                    BuildEvent::Log(line) => log.push(line),
                    BuildEvent::Stage(s) if s == "pack" => {
                        pack = true;
                        cancel.store(cancel_at_pack, Ordering::Relaxed);
                    }
                    BuildEvent::Stage(_) | BuildEvent::Progress(_) => {}
                    BuildEvent::Done(code, report) => {
                        assert!(pack, "{log:?}");
                        if cancel_at_pack {
                            assert_eq!(code, EXIT_CANCELLED, "{log:?}");
                            assert!(report.is_none());
                        } else {
                            assert_eq!(code, EXIT_BUILD_FAILED, "{log:?}");
                            let r = report.unwrap();
                            assert!(!r.build_ok && r.bitstream.is_none());
                            assert!(r.notes.iter().any(|s| s.contains("packing failed")));
                            // The comparator may compile in parallel with packing.
                            // The simulation must never run on a failed build.
                            assert!(!r.out_dir.join("check.log").exists());
                            assert!(!r.out_dir.join("check_stable.log").exists());
                            assert!(!log.iter().any(|line| line.starts_with("Simulation check:")));
                        }
                        break;
                    }
                }
            }
        });
    }
}

#[test]
#[ignore = "requires the native UP5K database, synthesis, routing and verification tools"]
fn configured_macs_retain_their_clock_pipeline_and_split_mode() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
    let tc = engine::NativeToolchain::detect(root).unwrap();
    let req = BuildRequest {
        force_rebuild: true,
        root: root.into(),
        wsl_distro: None,
        design_dir: Some(root.join("designs/hip_mac_up5k")),
        custom_files: vec![],
        device: "up5k".into(),
        package: "sg48".into(),
        top: "hip".into(),
        freq: 40.0,
        objective: Default::default(),
        effort: "default".into(),
        seeds: 1,
        route_top: None,
        sim: "auto".into(),
        auto_pins: false,
        allow_unconstrained: false,
        no_check: false,
        no_formal: false,
        scope: None, ..Default::default()
    };
    let (tx, rx) = mpsc::channel();
    engine::run_native_build(
        &tc,
        &read_devices(root),
        req,
        tx,
        || {},
        Arc::default(),
        Arc::default(),
    );
    let mut progress = Vec::new();
    let (code, report) = rx
        .into_iter()
        .find_map(|e| match e {
            BuildEvent::Done(code, report) => Some((code, report.unwrap())),
            BuildEvent::Progress(event) => {
                progress.push(event);
                None
            }
            _ => None,
        })
        .unwrap();
    assert_eq!(code, EXIT_OK, "{report:?}");
    let trials: Vec<_> = progress
        .iter()
        .filter_map(|update| match update {
            BuildProgress::Seeds { finished, total } => Some((*finished, *total)),
            _ => None,
        })
        .collect();
    assert_eq!(trials, [(0, 1), (1, 1)]);
    assert!(progress.iter().any(|event| matches!(
        event,
        BuildProgress::Checking {
            simulation: true,
            formal: true,
        }
    )));
    assert!(progress
        .iter()
        .any(|event| matches!(event, BuildProgress::ProofReady)));
    assert!(progress.iter().any(|event| matches!(event,
        BuildProgress::Timing { state, mhz, target }
            if state == &report.timing_state && *mhz == report.fmax && *target == report.target_mhz
    )));
    assert!(progress.iter().any(|event| matches!(event,
        BuildProgress::Simulation { state, line }
            if state == &report.check_state && line == &report.check_line
    )));
    assert_eq!(report.selected_seed, Some(1));
    assert!(
        report.formal_line.contains("2 matching hard blocks"),
        "{}",
        report.formal_line
    );
    assert_eq!(report.check_state, "pass");
    // Exercise both native readers of the actual route, including the
    // compact JSON emitted when the bundled nextpnr supports it.
    let mut analysis = fpgaflow_studio::analysis::AnalysisView::new();
    analysis.load_from_build(&report.out_dir);
    assert!(!analysis.in_ports.is_empty() && !analysis.out_ports.is_empty());
    assert_eq!(analysis.cell_type_counts.get("ICESTORM_DSP"), Some(&2));
    let mut planner = fpgaflow_studio::chip_planner::ChipPlanner::new();
    planner.load_build(&report.out_dir, &report.device, &report.package);
    assert!(planner.load_error.is_none(), "{:?}", planner.load_error);
    assert!(!planner.nets.is_empty());
    let macs: Vec<_> = planner
        .cells
        .iter()
        .filter(|cell| cell.cell_type == "ICESTORM_DSP")
        .collect();
    assert_eq!(macs.len(), 2);
    assert!(macs
        .iter()
        .all(|cell| !cell.bel.is_empty() && !cell.nets.is_empty()));

    let json = |file: &str| -> serde_json::Value {
        serde_json::from_slice(&std::fs::read(report.out_dir.join(file)).unwrap()).unwrap()
    };
    for (file, suffix) in [("synth.json", ""), ("post_route.json", "_DSP")] {
        let netlist = json(file);
        let cells = netlist["modules"]
            .as_object()
            .unwrap()
            .values()
            .map(|m| &m["cells"])
            .find(|cells| cells.get(format!("m0{suffix}")).is_some())
            .unwrap();
        let m0 = &cells[format!("m0{suffix}")];
        let m1 = &cells[format!("m1{suffix}")];
        for mac in [m0, m1] {
            assert_eq!(mac["type"], "SB_MAC16");
            assert!(mac["connections"]["CLK"][0].is_u64());
            assert!(mac["connections"]["CE"][0].is_u64());
        }
        for name in ["A_REG", "B_REG", "PIPELINE_16x16_MULT_REG2", "A_SIGNED"] {
            assert_eq!(m0["parameters"][name], "1", "{file} {name}");
        }
        for name in ["MODE_8x8", "TOP_8x8_MULT_REG", "BOT_8x8_MULT_REG"] {
            assert_eq!(m1["parameters"][name], "1", "{file} {name}");
        }
        assert!(m1["connections"]["ADDSUBTOP"][0].is_u64());
    }
}
