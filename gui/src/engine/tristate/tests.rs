// SPDX-License-Identifier: MPL-2.0
use super::*;
use std::sync::mpsc;

fn look(text: &str) -> bool {
    scan_text(text.as_bytes(), &mut |_| false).floats
}

#[test]
fn scan_finds_every_way_to_write_a_floating_net() {
    for text in [
        "assign y = e ? a : 1'bz;", "assign y = 'z;", "assign y = 8'hzz;", "assign y = 4'b1?01;", "assign y = 1'b Z;",
        "assign y = 3'sb0z1;", "assign y = 8'dz;", "bufif1 (y, a, e);", "notif0 g(y, a, e);", "nmos n(y, a, e);",
        "`define OFF 1'bz\nmodule m;", "assign y = 1'b`OFF;", "assign y = 4'h`X;", "assign y = `W'`V;",
        "`include \"missing.vh\"", "`include `NAME", "SB_IO #(.PIN_TYPE(6'b101001)) p();", "(* x = \"a\" *) OBZ o();",
    ] {
        assert!(look(text), "{text}");
    }
    for text in [
        "assign y = e ? a : 1'b0;", "// 1'bz\nassign y = 0;", "/* 'z bufif1 */ assign y = 8'hff;", "$display(\"%b 1'bz\", y);",
        "wire zed = 4'hZ0 == 0;".replace("4'hZ0", "4'hA0").as_str(), "assign y = a ? b : c;", "wire bufif1_en;",
        "assign y = 16'd12_000;", "assign y = 8'bxxxx_0000;", "`define W 8\nassign y = `W'd3;", "assign {a, b} = 2'b1 0;",
        "int x = '{0, 1};", "assign y = '1;",
    ] {
        assert!(!look(text), "{text}");
    }
}

#[test]
fn scan_follows_includes_and_counts_unreadable_files_as_undecided() {
    let dir = create_run_dir(&std::env::temp_dir(), "tristate_scan").unwrap();
    fs::create_dir(dir.join("inc")).unwrap();
    fs::write(dir.join("top.v"), "`include \"a.vh\"\nmodule top; endmodule\n").unwrap();
    fs::write(dir.join("inc/a.vh"), "`include \"b.vh\"\n`include \"a.vh\"\n").unwrap();
    fs::write(dir.join("inc/b.vh"), "`define ONE 1'b1\n").unwrap();
    let files = [dir.join("top.v")];
    let inc = dir.join("inc");
    assert_eq!(scan(&files, &[&inc]), Scan::default());
    assert!(scan(&files, &[]).floats, "an include that is not found is undecided");
    fs::write(dir.join("inc/b.vh"), "`define OFF 1'bz\n").unwrap();
    assert!(scan(&files, &[&inc]).floats);
    assert!(scan(&[dir.join("gone.v")], &[]).floats);
    let _ = fs::remove_dir_all(dir);
}

fn toolchain() -> NativeToolchain {
    NativeToolchain::detect(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()).unwrap()
}

fn yosys(tc: &NativeToolchain, dir: &Path, script: &str) {
    let mut cmd = objective::synthesis_command(tc, tc.synth.as_ref().unwrap(), dir);
    cmd.args(["-q", "-p", script]);
    let result = run_quiet(cmd, None, Some(Duration::from_secs(60)));
    assert!(result.success(), "{script}\n{}", result.output);
}

/// The plan for `source`, or the reason for a refusal. The files stay in `dir`.
fn plan(tc: &NativeToolchain, dir: &Path, source: &str) -> Result<Plan, String> {
    plan_for(tc, dir, source, "synth_ice40")
}

fn plan_for(tc: &NativeToolchain, dir: &Path, source: &str, mapper: &str) -> Result<Plan, String> {
    fs::write(dir.join("top.v"), source).unwrap();
    let (tx, _rx) = mpsc::channel();
    let ctx = Ctx { tx: &tx, repaint: &|| {}, cancel: &AtomicBool::new(false) };
    let read = "read_verilog -sv top.v";
    let exe = tc.synth.as_ref().unwrap();
    match prepare(tc, exe, &ctx, dir, &[dir.join("top.v")], read, "hierarchy -check -top top", mapper) {
        Ok(plan) => Ok(plan),
        Err(Stop::Refused(why)) => Err(why),
        Err(_) => panic!("the analysis stopped"),
    }
}

/// Maps the design for iCE40 and compares it with the source. Returns mismatches and floating samples.
fn simulate(tc: &NativeToolchain, dir: &Path, read: &str, ports: &CheckPorts) -> (u64, u64) {
    simulate_with(tc, dir, read, "synth_ice40 -top top", ports)
}

fn simulate_with(tc: &NativeToolchain, dir: &Path, read: &str, map: &str, ports: &CheckPorts) -> (u64, u64) {
    yosys(tc, dir, &format!(
        "{read}; {map}; rename top __gate_top; select __gate_top; \
         write_verilog -noattr -selected gate.v"
    ));
    let models = tc.synth.as_ref().unwrap().parent().unwrap().join("../share/yosys");
    let cells = models.join(if map.contains("ice40") { "ice40/cells_sim.v" } else { "simcells.v" });
    let mut tb = check_tb_with_pads("top", Some("__gate_top"), &ports.inputs, &ports.outputs, "clk", 600, 0, None, None,
        Some(ports), None);
    if map.contains("ice40") {
        tb.push_str("module \\$_TBUF_ (input A, E, output Y); assign Y = E ? A : 1'bz; endmodule\n");
    }
    fs::write(dir.join("tb.v"), tb).unwrap();
    let compile = tc.cmd(tc.iverilog.as_ref().unwrap()).current_dir(dir)
        .args(["-g2012", "-s", "__check_tb", "-o", "tb.vvp", "tb.v", "top.v", "gate.v"]).arg(cells).output().unwrap();
    assert!(compile.status.success(), "{}", String::from_utf8_lossy(&compile.stderr));
    let run = tc.cmd(tc.vvp.as_ref().unwrap()).current_dir(dir).args(["-n", "tb.vvp"]).output().unwrap();
    let text = String::from_utf8(run.stdout).unwrap();
    let line = text.lines().find(|l| l.starts_with("CHECK RESULT")).unwrap_or_else(|| panic!("{text}"));
    let field = |k: &str| line.split_whitespace().find_map(|w| w.strip_prefix(k)).unwrap().parse().unwrap();
    (field("mismatches="), field("floating="))
}

fn list(ports: &[(&str, usize)]) -> PortList {
    ports.iter().map(|(n, w)| (n.to_string(), *w)).collect()
}

/// Every source here floats in some state. The old mapping gets most of them wrong.
#[test]
#[ignore = "requires bundled Yosys and Icarus"]
fn rewritten_designs_float_like_the_source_and_the_old_mapping_does_not() {
    const INPUTS: &str = "input clk, input [1:0] s, input [3:0] a";
    let tc = toolchain();
    // Whether the old mapping is wrong, and the source.
    let cases = [
        ("case", true, "output reg [3:0] y);
            always @* case (s) 0: y = a; 1: y = ~a; default: y = 4'bz; endcase"),
        ("nested choice", true, "output [3:0] y);
            assign y = s[0] ? (s[1] ? a : 4'bz) : (a[0] ? 4'bz : ~a);"),
        ("part of a word", true, "output reg [3:0] y);
            always @* case (s) 0: y = a; 1: y = {2'bzz, a[1:0]}; 2: y = {a[3], 1'bz, 2'b10}; default: y = 4'b0zz1; endcase"),
        ("submodule", true, "output [3:0] y); drv #(4) u(s, a, y); endmodule
            module drv #(parameter W = 1)(input [1:0] s, input [W-1:0] a, output [W-1:0] o);
            reg [W-1:0] t; always @* case (s) 1: t = ~a; 2: t = a; default: t = {W{1'bz}}; endcase
            assign o = t;"),
        ("kept hierarchy", true, "output [3:0] y); drv u(s, a, y); endmodule
            (* keep_hierarchy *) module drv(input [1:0] s, input [3:0] a, output reg [3:0] o);
            always @* case (s) 0: o = a; 1: o = ~a; default: o = 4'bz; endcase"),
        ("several drivers", false, "output [3:0] y);
            assign y = s == 1 ? a : 4'bz; assign y = s == 2 ? ~a : 4'bz;"),
        ("gate primitives and a constant", true, "output [3:0] y);
            bufif0 g0(y[0], a[0], s[0]); bufif1 g1(y[1], a[1], s[0]); notif1 g2(y[2], a[2], s[1]); assign y[3] = 1'bz;"),
        ("table", true, "output reg [3:0] y); wire [5:0] n = {s, a};
            always @* case (n) 0: y = 3; 1: y = 9; 2: y = 4; 3: y = 7; 4: y = 1; 5: y = 12; 6: y = 5; 7: y = 0; 8: y = 15;
            9: y = 2; 10: y = 6; 11: y = 8; 12: y = 10; 13: y = 11; 14: y = 13; 15: y = 14; 16: y = 3; 17: y = 6; 18: y = 1;
            19: y = 9; 20: y = 2; 21: y = 4; 22: y = 5; 23: y = 7; default: y = 4'bz; endcase"),
        ("always off", true, "output [3:0] y); assign y = 4'bzzzz;"),
    ];
    let failed = std::sync::Mutex::new(Vec::new());
    std::thread::scope(|scope| {
        for (chunk, group) in cases.chunks(3).enumerate() {
            let failed = &failed;
            let tc = &tc;
            scope.spawn(move || for (name, wrong, body) in group {
                let dir = create_run_dir(&std::env::temp_dir(), &format!("tristate_{chunk}")).unwrap();
                let source = format!("module top({INPUTS}, {body}\nendmodule\n");
                let plan = plan(tc, &dir, &source).unwrap();
                let ports = CheckPorts {
                    inputs: list(&[("clk", 1), ("s", 2), ("a", 4)]), outputs: list(&[("y", 4)]), inouts: Vec::new(),
                    floating: plan.floating,
                };
                let read = plan.read.unwrap_or_else(|| panic!("{name}: nothing was rewritten"));
                let (errors, floating) = simulate(tc, &dir, &read, &ports);
                if errors > 0 || floating < 100 {
                    failed.lock().unwrap().push(format!("{name}: {errors} mismatches, {floating} floating"));
                }
                let old = "read_verilog -sv top.v; hierarchy -top top; proc; setattr -mod -unset keep_hierarchy; flatten";
                let (errors, _) = simulate(tc, &dir, old, &ports);
                if (errors > 100) != *wrong {
                    failed.lock().unwrap().push(format!("{name}: {errors} mismatches with the old mapping"));
                }
                let _ = fs::remove_dir_all(dir);
            });
        }
    });
    assert_eq!(failed.into_inner().unwrap(), Vec::<String>::new());
}

/// Registers and latches that store `z`: one register for the value, and one enable for all bits that float together.
#[test]
#[ignore = "requires bundled Yosys and Icarus"]
fn registers_that_store_z_get_an_enable_and_float_like_the_source() {
    let tc = toolchain();
    let ice = "synth_ice40 -top top";
    // No open device with this check has these cells.
    let generic = "synth -top top -noabc; tribuf";
    // How many enable bits the design needs, how to map it, and the source.
    let cases = [
        ("bus", 1, ice, "output reg [3:0] y); wire [3:0] t;
            assign t = s[0] ? a : 4'bz; assign t = s[1] ? ~a : 4'bz; always @(posedge clk) y <= t;"),
        ("bus that is always on", 0, ice, "output reg [3:0] y); wire [3:0] t;
            assign t = s[0] ? a : 4'bz; assign t = s[0] ? 4'bz : ~a; always @(posedge clk) y <= t;"),
        ("loop that is always on", 0, ice, "output reg [3:0] y); initial y = 5;
            always @(posedge clk) y <= s == 0 ? a : s[0] ^ s[1] ? {y[0], y[3:1]} : s == 3 ? ~a : 4'bz;"),
        ("start value and enable", 1, ice, "output reg [3:0] y); initial y = 4'bz;
            always @(posedge clk) if (s[1]) y <= s[0] ? a : 4'bz;"),
        ("asynchronous reset with a z in some bits", 2, ice, "output reg [3:0] y);
            always @(posedge clk or posedge s[1]) if (s[1]) y <= 4'b1z0z; else y <= s[0] ? a : 4'bz;"),
        ("synchronous reset with a z in some bits", 2, ice, "output reg [3:0] y); initial y = 4'bzz01;
            always @(posedge clk) if (s[1]) y <= 4'bzz01; else y <= s[0] ? a : 4'bz;"),
        ("only the reset gives a z", 1, ice, "output reg [3:0] y);
            always @(posedge clk) if (s == 2) y <= 4'bz; else y <= a;"),
        ("asynchronous load", 2, generic, "output reg [3:0] y);
            always @(posedge clk or posedge s[1]) if (s[1]) y <= {a[3:2], 2'bz}; else y <= s[0] ? ~a : 4'bz;"),
        ("latch", 1, generic, "output reg [3:0] y); always @* if (s[0]) y = s[1] ? a : 4'bz;"),
        ("latch that hides one", 2, generic, "output [3:0] y); reg [3:0] t; reg [3:0] r;
            always @* if (s[0]) t = s[1] ? a : 4'bz; always @(posedge clk) r <= t; assign y = r;"),
        ("one register feeds another", 2, ice, "output reg [3:0] y); reg [3:0] r;
            always @(posedge clk) begin r <= s[0] ? a : 4'bz; y <= s[1] ? r : 4'b1010; end"),
        ("two registers and a choice on one net", 2, ice, "output [3:0] y); reg [3:0] r1 = 4'bz, r2 = 4'b0;
            always @(posedge clk) begin r1 <= s == 0 ? a : 4'bz; r2 <= s == 1 ? ~a : 4'bz; end
            assign y = r1; assign y = r2; assign y = 1'b0 ? a : 4'bz;"),
        ("registers in modules on one net", 2, ice, "output [3:0] y);
            part u0(clk, s == 0, a, y); part u1(clk, s == 1, ~a, y); endmodule
            module part(input clk, on, input [3:0] a, output reg [3:0] y); always @(posedge clk) y <= on ? a : 4'bz;"),
        ("register that logic reads too", 1, ice, "output [3:0] y); reg [3:0] r = 0; wire [3:0] t;
            always @(posedge clk) r <= t; assign y = s[0] ? {r[0], r[3:1]} : 4'bz;
            assign t = s == 2 ? a ^ r : 4'bz; assign t = s[0] ? r : 4'bz;"),
    ];
    let failed = std::sync::Mutex::new(Vec::new());
    std::thread::scope(|scope| {
        for (chunk, group) in cases.chunks(4).enumerate() {
            let (failed, tc) = (&failed, &tc);
            scope.spawn(move || for (name, enables, map, body) in group {
                let dir = create_run_dir(&std::env::temp_dir(), &format!("tristate_store_{chunk}")).unwrap();
                let source = format!("module top(input clk, input [1:0] s, input [3:0] a, {body}\nendmodule\n");
                let mapper = if *map == ice { "synth_ice40" } else { "synth_gatemate" };
                let plan = plan_for(tc, &dir, &source, mapper).unwrap_or_else(|why| panic!("{name}: {why}"));
                let ports = CheckPorts {
                    inputs: list(&[("clk", 1), ("s", 2), ("a", 4)]), outputs: list(&[("y", 4)]), inouts: Vec::new(),
                    floating: plan.floating,
                };
                let read = plan.read.unwrap_or_else(|| panic!("{name}: nothing was rewritten"));
                let design = read_netlist(&dir.join(DESIGN_FILE)).unwrap();
                let added: usize = cells(&design["modules"]["top"]).filter(|(name, _)| name.ends_with("$enable"))
                    .map(|(_, c)| bits(&c["connections"]["Q"]).len()).sum();
                let (errors, floating) = simulate_with(tc, &dir, &read, map, &ports);
                if errors > 0 || added != *enables || (floating > 100) != (*enables > 0) {
                    failed.lock().unwrap().push(format!("{name}: {errors} mismatches, {added} enables, {floating} floating"));
                }
                let _ = fs::remove_dir_all(dir);
            });
        }
    });
    assert_eq!(failed.into_inner().unwrap(), Vec::<String>::new());
}

#[test]
#[ignore = "requires bundled Yosys"]
fn split_registers_keep_their_names() {
    let tc = toolchain();
    let dir = create_run_dir(&std::env::temp_dir(), "tristate_names").unwrap();
    let source = "module top(input clk, s, a, output reg y, output z, output reg other); reg kept = 1'bz; assign z = kept;
        always @(posedge clk) begin y <= s ? a : 1'bz; kept <= s ? 1'bz : ~a; other <= a ^ s; end endmodule\n";
    let read = plan(&tc, &dir, source).unwrap().read.unwrap();
    yosys(&tc, &dir, &format!("{read}; synth_ice40 -top top; autoname; write_json mapped.json"));
    let mapped = read_netlist(&dir.join("mapped.json")).unwrap();
    let mut names: Vec<_> = cells(&mapped["modules"]["top"]).filter(|(_, c)| c["type"].as_str().unwrap().starts_with("SB_DFF"))
        .map(|(name, _)| name.split("_SB_DFF").next().unwrap()).collect();
    names.sort();
    assert_eq!(names, ["kept", "kept_enable", "other", "y_enable", "y_value"]);
    let _ = fs::remove_dir_all(dir);
}

#[test]
#[ignore = "requires bundled Yosys and Icarus"]
fn bidirectional_pins_keep_their_external_level_and_repeated_outputs_get_buffers() {
    let tc = toolchain();
    let dir = create_run_dir(&std::env::temp_dir(), "tristate_io").unwrap();
    let source = "module top(input clk, input [1:0] s, input a, inout [1:0] io, output reg [1:0] seen, output o1, o2, back);
        reg [1:0] d; reg t; assign io = d; assign o1 = t; assign o2 = t; assign back = t ^ a;
        always @* case (s) 0: d = {a, ~a}; 1: d = {1'bz, a}; 2: d = {a, 1'bz}; default: d = 2'bz; endcase
        always @* case (s) 0: t = a; 1: t = ~a; default: t = 1'bz; endcase
        always @(posedge clk) seen <= io; endmodule\n";
    let plan = plan(&tc, &dir, source).unwrap();
    assert_eq!(plan.notes.len(), 1, "{:?}", plan.notes);
    assert!(plan.notes[0].starts_with("Logic inside the design reads a tri-state net: "), "{}", plan.notes[0]);
    let design = read_netlist(&dir.join(DESIGN_FILE)).unwrap();
    let buffers = cells(&design["modules"]["top"]).filter(|(_, c)| c["type"] == "$tribuf").count();
    assert_eq!(buffers, 4, "two bidirectional bits and one buffer for each output");
    let mut ports = CheckPorts {
        inputs: list(&[("clk", 1), ("s", 2), ("a", 1)]),
        outputs: list(&[("seen", 2), ("o1", 1), ("o2", 1), ("back", 1)]),
        inouts: vec!["io".into()], floating: plan.floating,
    };
    cyclonev::pad::observe(&mut ports, &list(&[("io", 2)])).unwrap();
    let (errors, floating) = simulate(&tc, &dir, "read_json tristate.json", &ports);
    assert_eq!(errors, 0);
    assert!(floating > 200, "{floating}");
    // The external level reaches logic, so a pad that never drives or always drives is found.
    let gate = fs::read_to_string(dir.join("tristate.json")).unwrap();
    let mut always = serde_json::from_str::<Value>(&gate).unwrap();
    for (_, c) in always["modules"]["top"]["cells"].as_object_mut().unwrap().iter_mut().filter(|(_, c)| c["type"] == "$tribuf") {
        c["connections"]["EN"] = json!(["1"]);
    }
    fs::write(dir.join("always.json"), always.to_string()).unwrap();
    assert!(simulate(&tc, &dir, "read_json always.json", &ports).0 > 100);
    let _ = fs::remove_dir_all(dir);
}

#[test]
#[ignore = "requires bundled Yosys"]
fn designs_that_cannot_float_correctly_are_refused_and_others_are_left_alone() {
    let tc = toolchain();
    let dir = create_run_dir(&std::env::temp_dir(), "tristate_refuse").unwrap();
    let run = |body: &str| plan(&tc, &dir, &format!("module top(input clk, a, b, s, output reg q, output y);\n{body}\nendmodule\n"));
    for (body, why) in [
        ("assign y = s ? a : 1'bz; assign y = b;", "Net y has a tri-state driver and another driver that is always on."),
        ("wire t = s ? a : 1'bz; assign t = b & a; assign y = ~t;", "has a tri-state driver and another driver"),
        ("wire [3:0] t = s ? {4{a}} : 4'bz; assign y = t[{a, b}];", "Output y can get its 'z' through the statement at top.v:2."),
        ("wire [3:0] t = s ? {4{a}} : 4'bz; assign y = t >> a;", "cannot follow a 'z' through a shift, an index, a memory"),
        ("reg [1:0] m [0:3]; always @(posedge clk) m[{a, b}] <= s ? 2'd1 : 2'bz; assign y = m[{b, a}][0];", "Output y can get its 'z'"),
        ("reg [3:0] d; always @(posedge clk) d[{a, b}] <= s ? a : 1'bz; assign y = d[0];", "put (* nowrshmsk *) before a register"),
        ("reg [3:0] d; always @(posedge clk) d[{a, b}] <= s ? a : 1'bz; always @(posedge clk) q <= d[2];", "Output q can get its 'z'"),
        ("part #(1'bz) u0(clk, s & a, a, y); part #(1'b0) u1(clk, s & b, b, y); endmodule
            module part #(parameter I = 0)(input clk, on, a, output reg y); initial y = I; always @(posedge clk) y <= on ? a : 1'bz;",
            "Registers with different start values drive y. Give them the same start value."),
        ("part u0(clk, s, a, y); assign y = b ? a : 1'bz; endmodule
            module part(input clk, on, a, output reg y); always @(posedge clk) y <= on ? a : ~y;",
            "has a tri-state driver and another driver that is always on"),
        ("part u0(clk, s, a, b, y); assign y = b ? a : 1'bz; endmodule
            module part(input clk, on, a, b, output reg y); always @(posedge clk) y <= on ? a : b ? y : 1'bz;",
            "can store 'z', shares net y with other drivers and is read again."),
        ("notif0 g(y, a, s);", "notif0"),
    ] {
        match run(body) {
            Err(text) => assert!(text.contains(why), "{body}: {text}"),
            Ok(_) => panic!("{body} was accepted"),
        }
    }
    // The enable of these gates is constant, so nothing but the text shows them.
    for body in ["notif0 g(y, a, 1'b1);", "part #(1) p(y, a); endmodule module part #(parameter N = 0)(output y, input a); notif0 g(y, a, 1'b0);"] {
        assert!(run(body).err().is_some_and(|why| why.contains("notif0")), "{body}");
    }
    // An unused notif0 module does not matter.
    assert!(run("assign y = s ? a : 1'bz; endmodule module spare(input a, s, output y); notif0 g(y, a, s);").is_ok());

    // A 'z' that never gets into the memory or never reaches a pin is no reason to refuse.
    for body in [
        "wire t = s ? a : 1'bz; reg [1:0] m [0:3]; always @(posedge clk) if (s) m[{a, b}] <= {b, t}; assign y = m[{b, a}][0];",
        "wire [3:0] t = s ? {4{a}} : 4'bz; assign y = t[{a, b}] ^ a;",
        "(* nowrshmsk *) reg [3:0] d; always @(posedge clk) d[{a, b}] <= s ? a : 1'bz; assign y = d[0];",
    ] {
        assert!(run(body).is_ok(), "{body}: {:?}", run(body).err());
    }

    // `tribuf` handles these, so the sources go to synthesis unchanged.
    for body in ["assign y = s ? a : 1'bz;", "assign y = s ? 1'bz : a ^ b;", "bufif1 g(y, a, s);"] {
        let plan = run(body).unwrap();
        assert!(plan.read.is_none() && plan.notes.is_empty() && plan.floating.compared("y", 0), "{body}");
        assert!(!dir.join(DESIGN_FILE).exists());
    }
    // No tri-state logic: no analysis at all.
    let _ = fs::remove_file(dir.join(LOG_FILE));
    let plan = run("assign y = s ? a : b; always @(posedge clk) q <= a;").unwrap();
    assert!(plan.read.is_none() && plan.floating == Floating::default());
    assert!(!dir.join(LOG_FILE).exists());
    // Logic that reads a tri-state net or a register that stores 'z' keeps its mapping and gets a note.
    for body in ["wire t = s ? a : 1'bz; assign y = t & b;", "always @(posedge clk) q <= (s ? a : 1'bz); assign y = q & b;"] {
        let text = body.replace("q <=", "r <=").replace("= q &", "= r &");
        let plan = run(&format!("reg r; {text}")).unwrap();
        assert!(plan.read.is_none(), "{body}");
        assert!(plan.notes[0].contains("became ordinary logic"), "{:?}", plan.notes);
    }
    let _ = fs::remove_dir_all(dir);
}

#[test]
#[ignore = "requires bundled Yosys"]
fn undriven_outputs_are_not_requests_to_float() {
    let tc = toolchain();
    let dir = create_run_dir(&std::env::temp_dir(), "tristate_open").unwrap();
    let source = "module top(input a, s, output [1:0] y, output [1:0] open, output half);
        wire w; assign half = w; assign open[1] = a;
        reg [1:0] t; always @* case ({a, s}) 0: t = 2'b10; 1: t = 2'b01; default: t = 2'bz; endcase assign y = t; endmodule\n";
    let plan = plan(&tc, &dir, source).unwrap();
    assert!(plan.read.is_some());
    let compared = |port, i| plan.floating.compared(port, i);
    assert!(compared("y", 0) && compared("y", 1) && compared("open", 1));
    assert!(!compared("open", 0) && !compared("half", 0));
    let _ = fs::remove_dir_all(dir);
}

#[test]
fn registers_on_bidirectional_ports_get_their_own_name() {
    let text = "module __gate_top(io, bus, q);\n  inout io;\n  reg io = 1'h0;\n  inout [1:0] bus;\n  reg [1:0] bus;\n  \
        inout pad;\n  wire pad;\n  output q;\n  wire q;\n  wire io_reg;\n  wire bio;\n  always @(posedge clk)\n    io <= bio;\n  \
        always @(posedge clk)\n    bus[1] <= io;\n  BB b (.io(io), .x(\\io ));\n  assign q = bus[0] ^ io_reg;\nendmodule\n";
    let wanted = "module __gate_top(io, bus, q);\n  inout io;\n  wire io;\n  reg io_reg_ = 1'h0;\n  assign io = io_reg_;\n  \
        inout [1:0] bus;\n  wire [1:0] bus;\n  reg [1:0] bus_reg;\n  assign bus = bus_reg;\n  \
        inout pad;\n  wire pad;\n  output q;\n  wire q;\n  wire io_reg;\n  wire bio;\n  always @(posedge clk)\n    io_reg_ <= bio;\n  \
        always @(posedge clk)\n    bus_reg[1] <= io_reg_;\n  BB b (.io(io_reg_), .x(\\io ));\n  assign q = bus_reg[0] ^ io_reg;\nendmodule\n";
    assert_eq!(separate_registers(text).as_deref(), Some(wanted));
    assert_eq!(separate_registers(&text.replace('\n', "\r\n")).as_deref(), Some(wanted));
    assert_eq!(separate_registers("module t(io);\n  inout io;\n  wire io;\nendmodule\n"), None);
}

#[test]
fn pads_of_every_family_give_the_same_value_and_enable() {
    let cell = |kind: &str, parameters: Value, pins: Value| {
        let mut module = json!({"ports": {}, "netnames": {}, "cells": {"p": {
            "type": kind, "parameters": parameters, "connections": pins, "port_directions": {}
        }}});
        let mut n = Netlist::new(&mut module);
        pads(&mut n).map(|mut found| {
            let pad = found.remove(&9).expect("the package pin");
            let inverted = |b: Bit| cells(n.module).any(|(_, c)| c["type"] == "$not" && c["connections"] == json!({"A": [3], "Y": [b]}));
            let show = |b: Bit| match b {
                0 => "0", 1 => "1", 2 => "value", 3 => "pin",
                b if inverted(b) => "!pin",
                _ => "?",
            };
            (show(pad.value), show(pad.enable), pad.read)
        })
    };
    let none = || json!({});
    assert_eq!(cell("$_TBUF_", none(), json!({"A": [2], "E": [3], "Y": [9]})), Some(("value", "pin", None)));
    for kind in ["OBZ", "OBUFT"] {
        assert_eq!(cell(kind, none(), json!({"I": [2], "T": [3], "O": [9]})), Some(("value", "!pin", None)));
    }
    assert_eq!(cell("TBUF", none(), json!({"I": [2], "OEN": [3], "O": [9]})), Some(("value", "!pin", None)));
    assert_eq!(cell("BB", none(), json!({"I": [2], "T": [3], "O": [4], "B": [9]})), Some(("value", "!pin", Some(vec![4]))));
    assert_eq!(cell("CC_TOBUF", none(), json!({"A": [2], "T": [3], "O": [9]})), Some(("value", "!pin", None)));
    assert_eq!(cell("CC_IOBUF", none(), json!({"A": [2], "T": [3], "Y": [4], "IO": [9]})),
        Some(("value", "!pin", Some(vec![4]))));
    assert_eq!(cell("MISTRAL_IO", none(), json!({"I": [2], "OE": [3], "O": [], "PAD": [9]})),
        Some(("value", "pin", Some(vec![]))));
    for enable in ["OEN", "T"] {
        assert_eq!(cell("IOBUF", none(), json!({"I": [2], enable: [3], "O": [4], "IO": [9]})),
            Some(("value", "!pin", Some(vec![4]))));
    }
    let ice = |mode: &str| cell("SB_IO", json!({"PIN_TYPE": mode}),
        json!({"D_OUT_0": [2], "OUTPUT_ENABLE": [3], "D_IN_0": [4], "PACKAGE_PIN": [9]}));
    assert_eq!(ice("00000000000000000000000000101001"), Some(("value", "pin", Some(vec![4]))));
    assert_eq!(ice("011001"), Some(("value", "1", Some(vec![4]))));
    assert_eq!(ice("000001"), Some(("0", "0", Some(vec![4]))));
    assert_eq!(ice("110100"), None, "a registered enable is not a plain level");
    let trellis = |dir: &str| cell("TRELLIS_IO", json!({"DIR": dir}), json!({"I": [2], "T": [3], "O": [], "B": [9]}));
    assert_eq!(trellis("BIDIR"), Some(("value", "!pin", Some(vec![]))));
    assert_eq!(trellis("OUTPUT"), Some(("value", "!pin", Some(vec![]))));
    assert_eq!(cell("TRELLIS_IO", json!({"DIR": "OUTPUT"}), json!({"I": [2], "T": [], "O": [], "B": [9]})),
        Some(("value", "1", Some(vec![]))));
    assert_eq!(trellis("INPUT"), Some(("0", "0", Some(vec![]))));
    for kind in ["SEIO33_CORE", "SEIO18_CORE", "DIFFIO18_CORE"] {
        let nexus = |t: &str, i: &str| cell(kind, json!({"TMUX": t, "IMUX": i}), json!({"I": [2], "T": [3], "O": [], "B": [9]}));
        assert_eq!(nexus("T", "I"), Some(("value", "!pin", Some(vec![]))));
        assert_eq!(nexus("INV", "0 "), Some(("0", "pin", Some(vec![]))));
        assert_eq!(nexus("1 ", "I"), Some(("0", "0", Some(vec![]))));
        assert_eq!(nexus("0", "1"), Some(("1", "1", Some(vec![]))));
    }
}

/// Changes one thing in the routed netlist at a time. Only the correct one may pass the proof.
#[test]
#[ignore = "requires bundled Yosys"]
fn formal_check_covers_the_value_the_enable_and_the_read_level() {
    let tc = toolchain();
    let (tx, _rx) = mpsc::channel();
    let cancel = AtomicBool::new(false);
    let ctx = Ctx { tx: &tx, repaint: &|| {}, cancel: &cancel };
    let dir = create_run_dir(&std::env::temp_dir(), "tristate_formal").unwrap();
    fs::write(dir.join("io_stubs.v"), IO_STUBS_V).unwrap();
    fs::write(dir.join("gold.v"), "module top(input clk, a, b, e, inout io, output y, output reg q);
        initial q = 0; always @(posedge clk) q <= q ^ io;
        assign y = e ? a ^ q : 1'bz; assign io = b & e ? q : 1'bz; endmodule\n").unwrap();
    yosys(&tc, &dir, "read_verilog gold.v; proc; tribuf -logic; opt_clean; simplemap t:$tribuf; write_json synth_formal.json");
    let lib = "read_verilog -overwrite -DFPGAFLOW_FORMAL io_stubs.v";
    let good = ["a ^ q", "e", "q", "b & e", "q ^ i"];
    let mut variants = vec![(good, true)];
    for (i, wrong) in [(0, "a"), (1, "b"), (1, "~e"), (2, "~q"), (3, "b"), (4, "q ^ (b & e ? q : i)")] {
        let mut v = good;
        v[i] = wrong;
        variants.push((v, false));
    }
    for ([y, ye, o, oe, d], expected) in variants {
        fs::write(dir.join("gate.v"), format!("(* blackbox *) module SB_IO(inout PACKAGE_PIN, input OUTPUT_ENABLE, D_OUT_0, output D_IN_0);
            parameter [5:0] PIN_TYPE = 0; endmodule
            module top(input clk, a, b, e, inout io, output y, output reg q); wire i;
            initial q = 0; always @(posedge clk) q <= {d};
            SB_IO #(.PIN_TYPE(6'b101001)) p0(.PACKAGE_PIN(y), .OUTPUT_ENABLE({ye}), .D_OUT_0({y}));
            SB_IO #(.PIN_TYPE(6'b101001)) p1(.PACKAGE_PIN(io), .OUTPUT_ENABLE({oe}), .D_OUT_0({o}), .D_IN_0(i)); endmodule\n")).unwrap();
        yosys(&tc, &dir, "read_verilog gate.v; hierarchy -top top; proc; opt_clean; delete SB_IO; write_json post_route.json");
        let post = fs::read_to_string(dir.join("post_route.json")).unwrap();
        let pins = separate(&dir, "top", lib, &post).expect("known pads");
        let result = transition::prove(&tc, &ctx, &pins.dir, "top", lib, &pins.post, Duration::from_secs(30)).ok().unwrap();
        assert_eq!(result.is_some_and(|r| r.state == "pass"), expected, "{y} / {ye} / {o} / {oe} / {d}");
        let folder = pins.dir.clone();
        drop(pins);
        assert!(!folder.exists());
    }
    let _ = fs::remove_dir_all(dir);
}

/// Writes the designs of the Python fuzzer with their test benches. A bench drives the source and `dut_syn` with
/// the same inputs and compares every bit that is not 'x' in the source, also 'z'.
const GENERATOR: &str = r##"
import sys, pathlib, random
sys.path[:0] = [sys.argv[1]]
import fuzz_open_tristate as fuzz

def registers(seed):
    """Registers that store a z and read each other, buses that they share, and a pin that is read back."""
    rng = random.Random(seed)
    w = rng.randint(1, 4)
    port = lambda name, direction, width, **more: fuzz.Port(name, direction, width, width - 1, 0, **more)
    ports = [port("clk", "input", 1, is_clk=True), port("rst", "input", 1), port("s", "input", 3), port("a", "input", w),
             port("b", "input", w), port("y", "output", w), port("q", "output", w, is_reg=True), port("n", "output", w)]
    names, buses, both = [f"r{i}" for i in range(rng.randint(1, 4))] + ["q"], ["t0", "t1"], rng.random() < 0.4
    if both:
        ports.append(port("io", "inout", w, read_by_dut=True))
    literal = lambda digits: f"{w}'b" + "".join(rng.choice(digits) for _ in range(w))
    def value(depth, others):
        pick = rng.random()
        if depth and pick < 0.45:
            return f"(s[{rng.randrange(3)}] ? {value(depth - 1, others)} : {value(depth - 1, others)})"
        if pick < 0.6:
            return literal("z")
        if pick < 0.68:
            return literal("01z")
        if pick < 0.88 or not others:
            return rng.choice(["a", "b", "~a", "a ^ b"])
        return rng.choice(others)
    body = [f"reg [{w - 1}:0] {name};" for name in names[:-1]] + [f"wire [{w - 1}:0] {', '.join(buses)};"]
    levels, stores = ["io"] if both else [], []
    for name in names:
        reset, start = rng.choice(["", "", "sync", "async"]), literal(rng.choice(["z", "01z", "01"]))
        # ECP5 needs the same start and reset value for an asynchronous reset.
        body.append(f"initial {name} = {start};")
        body.append(f"always @(posedge clk{' or posedge rst' if reset == 'async' else ''})")
        if reset:
            body.append(f"if (rst) {name} <= {start if reset == 'async' else literal('01z')}; else")
        if rng.random() < 0.4:
            body.append(f"if (s[{rng.randrange(3)}])")
        body.append(f"{name} <= {value(2, names + buses + levels)};")
        stores += [name] if "'b" + "z" * w in body[-1] else []
    for i, bus in enumerate(buses):
        for k in range(rng.randint(1, 3)):
            body.append(f"assign {bus} = s == {k} ? {value(1, names + buses[:i])} : {w}'bz;")
        # A net with several drivers must not have one that is always on, not even for one bit.
        if stores and rng.random() < 0.4:
            body.append(f"assign {bus} = {rng.choice(stores)};")
    body.append(f"assign y = {value(1, names + buses)};")
    body.append(f"assign n = {rng.choice(names + buses)} ^ {rng.choice(names + buses + levels)};")
    if both:
        body.append(f"assign io = {rng.choice([value(2, names + buses), rng.choice(names)])};")
        if stores and "'b" + "z" * w in body[-1] and rng.random() < 0.6:
            body.append(f"assign io = {rng.choice(stores)};")
    return fuzz.Design(seed, "registers", fuzz.wrap_module(ports, body), ports, sequential=True)

for seed in range(int(sys.argv[3]), int(sys.argv[4])):
    design = registers(seed) if seed % 4 == 3 else fuzz.generate_design(seed - seed // 4)
    folder = pathlib.Path(sys.argv[2]) / f"s{seed}"
    folder.mkdir()
    bench = []
    for line in fuzz.build_testbench(design, False, True).splitlines():
        # A netlist does not keep the order of the ports.
        head, found, rest = line.partition(" u_syn(")
        nets = [f".{port.name}({net})" for port, net in zip(design.ports, rest[:-2].split(", "))]
        bench.append(head + found + ", ".join(nets) + ");" if found else line)
    (folder / "bench.v").write_text("\n".join(["`timescale 1ns/1ns", design.verilog, *bench, ""]), encoding="utf-8")
    (folder / "design.v").write_text(design.verilog, encoding="utf-8")
    (folder / "kind").write_text(design.kind)
"##;

/// Takes one random design through the analysis and the mapping scripts of the engine. Returns whether the design was
/// rewritten, or None for a refusal that the generator asks for.
fn compare_random(tc: &NativeToolchain, dir: &Path, family: &str) -> Result<Option<bool>, String> {
    let source = fs::read_to_string(dir.join("design.v")).unwrap();
    let mut family = family;
    let mut plan = plan_for(tc, dir, &source, &format!("synth_{family}"));
    if fs::read_to_string(dir.join(LOG_FILE)).is_ok_and(|log| log.contains("ERROR: Latch inferred")) {
        // The scripts of these families refuse latches.
        family = "gatemate";
        plan = plan_for(tc, dir, &source, "synth_gatemate");
    }
    let plan = match plan {
        Ok(plan) => plan,
        Err(why) if source.contains("notif0") && why.contains("notif0") => return Ok(None),
        Err(why) if source.contains("dy[") && !source.contains("nowrshmsk") && why.contains("nowrshmsk") => return Ok(None),
        Err(why) => return Err(format!("refused: {why}")),
    };
    if plan.notes.iter().any(|n| n.starts_with("Could not")) {
        return Err(plan.notes.join(" "));
    }
    let rewritten = plan.read.is_some();
    let read = plan.read.unwrap_or_else(|| "read_verilog -sv top.v".into());
    let ice = "synth_ice40 -device hx -top top -run";
    let map = match family {
        "ice40" => format!("{ice} :coarse; addsub1; shiftneg; {ice} coarse: {}", ice40_mapping(&[dir.join("top.v")])),
        "ecp5" => "synth_ecp5 -top top".into(),
        _ => "synth_gatemate -luttree -top top".into(),
    };
    let script = format!(
        "{read}; hierarchy -top top; {map}; rename top dut_syn; select dut_syn; write_verilog -noattr -selected gate.v"
    );
    let synthesize = |script: &str| {
        let mut cmd = objective::synthesis_command(tc, tc.synth.as_ref().unwrap(), dir);
        cmd.args(["-q", "-p", script]);
        run_quiet(cmd, None, Some(Duration::from_secs(60)))
    };
    let mut result = synthesize(&script);
    if let Some(script) = ice40_retry(&script, &result.output).filter(|_| !result.success()) {
        result = synthesize(&script);
    }
    if !result.success() {
        return Err(format!("synthesis failed: {}", result.output));
    }
    let models = tc.synth.as_ref().unwrap().parent().unwrap().join("../share/yosys").join(family);
    fs::write(dir.join("tbuf.v"), "module \\$_TBUF_ (input A, E, output Y); assign Y = E ? A : 1'bz; endmodule\n").unwrap();
    let compile = tc.cmd(tc.iverilog.as_ref().unwrap()).current_dir(dir)
        .args(["-g2012", "-DNO_INCLUDES", "-s", "bench", "-o", "tb.vvp", "-l", "tbuf.v", "-l"]).arg(models.join("cells_sim.v")).arg("-I").arg(&models)
        .args(["bench.v", "gate.v"])
        .output().unwrap();
    if !compile.status.success() {
        return Err(format!("the simulator refused it: {}", String::from_utf8_lossy(&compile.stderr)));
    }
    let run = tc.cmd(tc.vvp.as_ref().unwrap()).current_dir(dir).args(["-n", "tb.vvp"]).output().unwrap();
    let text = String::from_utf8_lossy(&run.stdout).into_owned();
    if text.starts_with("OK ") { Ok(Some(rewritten)) } else { Err(text.trim().into()) }
}

/// `LOGICROOK_TRISTATE_SEEDS=300-600` runs other designs. `LOGICROOK_TRISTATE_KEEP` names a folder for the failures.
#[test]
#[ignore = "requires bundled Yosys, Icarus and Python, and takes about a minute"]
fn random_designs_float_like_their_sources() {
    let tc = toolchain();
    let tests = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().join("tests/nextpnr");
    let seeds = std::env::var("LOGICROOK_TRISTATE_SEEDS").unwrap_or_else(|_| "0-300".into());
    let (first, last) = seeds.split_once('-').map(|(a, b)| (a.parse::<usize>().unwrap(), b.parse::<usize>().unwrap())).unwrap();
    let root = create_run_dir(&std::env::temp_dir(), "tristate_random").unwrap();
    let made = std::process::Command::new("python").args(["-c", GENERATOR]).args([&tests, &root])
        .args([first.to_string(), last.to_string()]).output().unwrap();
    assert!(made.status.success(), "{}", String::from_utf8_lossy(&made.stderr));
    let next = std::sync::atomic::AtomicUsize::new(first);
    let results = std::sync::Mutex::new(Vec::new());
    std::thread::scope(|scope| {
        for _ in 0..4 {
            scope.spawn(|| loop {
                let seed = next.fetch_add(1, Ordering::Relaxed);
                if seed >= last {
                    break;
                }
                let dir = root.join(format!("s{seed}"));
                let kind = fs::read_to_string(dir.join("kind")).unwrap();
                // Each of the 20 kinds alternates between the families.
                let family = if (seed + seed / 40) % 2 == 0 { "ice40" } else { "ecp5" };
                let result = std::panic::catch_unwind(|| compare_random(&tc, &dir, family)).unwrap_or_else(|_| Err("panic".into()));
                if let (Err(_), Ok(keep)) = (&result, std::env::var("LOGICROOK_TRISTATE_KEEP")) {
                    let _ = fs::rename(&dir, Path::new(&keep).join(format!("s{seed}")));
                }
                let _ = fs::remove_dir_all(&dir);
                results.lock().unwrap().push((seed, format!("{family} {kind}"), result));
            });
        }
    });
    let _ = fs::remove_dir_all(root);
    let mut results = results.into_inner().unwrap();
    results.sort_by_key(|r| r.0);
    let count = |want: &dyn Fn(&Result<Option<bool>, String>) -> bool| results.iter().filter(|r| want(&r.2)).count();
    let failed: Vec<_> = results.iter()
        .filter_map(|(seed, kind, r)| Some(format!("{seed} {kind}: {}", r.as_ref().err()?.chars().take(400).collect::<String>()))).collect();
    println!(
        "{} designs: {} equal ({} rewritten), {} refused as expected, {} failed", results.len(), count(&|r| matches!(r, Ok(Some(_)))),
        count(&|r| *r == Ok(Some(true))), count(&|r| *r == Ok(None)), failed.len()
    );
    assert!(failed.is_empty(), "{}", failed.join("\n"));
}
