// SPDX-License-Identifier: MPL-2.0
//! Replay the real routed examples with injected faults. Keep the reference
//! RTL, gold netlist, stimulus and pin assignments unchanged.
use super::super::*;

fn corrupt(cells: &mut serde_json::Map<String, Value>, case: &str, gm: bool) {
    let (ty, pin) = match (case, gm) {
        ("ram20" | "ram40" | "ram8", _) => ("RAM", "INIT_00"),
        ("m10k", _) => ("MISTRAL_M10K", "INIT"),
        ("mlab", _) => ("MISTRAL_MLAB", "B1ADDR"),
        ("bidir" | "tristate", true) => ("IOSEL", "OUT3"),
        ("bidir" | "tristate", false) => ("MISTRAL_IO", "OE"),
        ("product" | "gpio" | "pll", true) => ("IOSEL", "OUT1"),
        ("product", false) => ("MISTRAL_OB", "I"),
        ("clocks", _) => ("MISTRAL_CLKBUF", "A"),
        _ => panic!("Unknown case"),
    };
    let mut targets = cells.values_mut().filter(|c| {
        c["type"] == ty && (pin.starts_with("INIT") || c["connections"][pin][0].is_u64())
    });
    let first = targets.next().unwrap();
    if pin.starts_with("INIT") {
        // Clear programmed bits, leaving zero-filled unused halves alone.
        for (k, v) in first["parameters"].as_object_mut().unwrap() {
            if k.starts_with("INIT") {
                *v = serde_json::json!("0".repeat(v.as_str().unwrap().len()));
            }
        }
    } else if pin == "B1ADDR" {
        first["connections"][pin].as_array_mut().unwrap().swap(0, 1);
    } else if pin == "OUT3" || pin == "OE" {
        first["connections"][pin] = first["connections"][if gm { "OUT1" } else { "I" }].clone();
    } else {
        // A 5x PLL shifts the same sampled input through five adjacent
        // bits. Swap the two ends so the sample spans reference cycles.
        let mut distinct = targets.filter(|c| c["connections"][pin] != first["connections"][pin]);
        let second = if case == "pll" {
            distinct.last()
        } else {
            distinct.next()
        }
        .unwrap();
        std::mem::swap(
            &mut first["connections"][pin],
            &mut second["connections"][pin],
        );
    }
}

#[test]
#[ignore = "requires --features exports from both Python checks and bundled tools"]
fn routed_feature_faults() {
    let base = PathBuf::from(std::env::var_os("FPGAFLOW_FEATURE_WORK").unwrap());
    let tc =
        NativeToolchain::detect(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()).unwrap();
    let (tx, _rx) = mpsc::channel();
    let ctx = Ctx {
        tx: &tx,
        repaint: &|| {},
        cancel: &AtomicBool::new(false),
    };
    for family in ["gatemate", "cyclonev"] {
        let gm = family == "gatemate";
        let specific = if gm {
            ["ram20", "ram40", "gpio"]
        } else {
            ["m10k", "mlab", "clocks"]
        };
        for case in specific
            .into_iter()
            .chain(gm.then_some("ram8"))
            .chain(gm.then_some("pll"))
            .chain(["tristate", "bidir", "product"])
        {
            eprintln!("Checking injected {family} {case} fault");
            let src = base.join(format!("{family}-{case}-src"));
            let out = base.join(format!("{family}-{case}"));
            let dir = test_dir().unwrap();
            let gold = read_netlist(&out.join("synth.json")).unwrap();
            let mut interface = synth_interface(Some(&gold), "demo", family, "");
            super::pad::observe(&mut interface.check_ports, &interface.ports).unwrap();
            tie_unrouted_inputs(gold, &dir.join("synth_formal.json"), false, false).unwrap();
            let mut routed = read_netlist(&out.join("post_pnr.json")).unwrap();
            let c = if gm {
                gatemate::parse(&fs::read_to_string(src.join("demo.ccf")).unwrap())
            } else {
                ParsedConstraints::default()
            };
            let prepare = |data: &Value| {
                let bytes = serde_json::to_vec(data).unwrap();
                if gm {
                    gatemate::netlist::prepare(&bytes, &dir, &c, "CCGM1A1", Some("clk"), &mut Vec::new())
                } else {
                    super::netlist::prepare(&bytes, &dir)
                }
            };
            let original = prepare(&routed).unwrap();
            if case == "pll" {
                let mut bad = routed.clone();
                bad["modules"]["top"]["cells"]["pll"]["parameters"]["CFG_A_M1"] =
                    serde_json::json!("000011");
                assert!(prepare(&bad).is_err());
            }
            if case == "gpio" {
                for key in [
                    "DRIVE",
                    "SLEW",
                    "PULLUP",
                    "PULLDOWN",
                    "SCHMITT_TRIGGER",
                    "REF0",
                ] {
                    let mut bad = routed.clone();
                    let cell = bad["modules"]["top"]["cells"]
                        .as_object_mut()
                        .unwrap()
                        .values_mut()
                        .find(|v| v["parameters"].get(key).is_some())
                        .unwrap();
                    let v = &mut cell["parameters"][key];
                    *v = serde_json::json!(v
                        .as_str()
                        .unwrap()
                        .chars()
                        .map(|b| if b == '0' { '1' } else { '0' })
                        .collect::<String>());
                    assert!(prepare(&bad).is_err(), "undetected {key}");
                }
            }
            corrupt(
                routed["modules"]["top"]["cells"].as_object_mut().unwrap(),
                case,
                gm,
            );
            let post = prepare(&routed).unwrap();
            assert_ne!(original, post);
            let lib = simulation_models(family, "", &post);
            let mut cmd = tc.standalone_cmd(tc.synth.as_ref().unwrap());
            cmd.current_dir(&dir)
                .args(["-q", "-p", &post_route_model_script("demo", &lib)]);
            let model = ctx.run(cmd, Some(Duration::from_secs(60))).ok().unwrap();
            assert!(model.success(), "{}", model.output);
            let program = compile_post_pnr_check(
                &tc,
                &ctx,
                tc.iverilog.as_ref().unwrap(),
                &dir,
                &src,
                &[src.join("demo.v")],
                "demo",
                "clk",
                &interface.check_ports,
                &post,
                10,
                None,
                None,
            )
            .ok()
            .unwrap();
            let sim = run_compiled_check(&tc, &ctx, tc.vvp.as_ref().unwrap(), &dir, program, 10)
                .ok()
                .unwrap();
            assert_eq!(sim.state, "fail", "{}", sim.line);
            if super::ram_proof::needed(&post) || super::pad::needed(&post) {
                let result = super::ram_proof::prove(
                    &tc,
                    &ctx,
                    &dir,
                    "demo",
                    &lib,
                    &post,
                    Duration::from_secs(20),
                )
                .ok()
                .unwrap()
                .unwrap();
                assert_ne!(result.state, "pass", "{}", result.line);
            }
        }
    }
}
