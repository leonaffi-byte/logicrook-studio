// SPDX-License-Identifier: MPL-2.0
use super::*;
use serde_json::json;

fn fixture() -> (Value, CheckPorts) {
    let ports = CheckPorts {
        inputs: vec![
            ("clk".into(), 1),
            ("d".into(), 1),
            ("en".into(), 1),
            ("rst".into(), 1),
        ],
        outputs: vec![("q".into(), 2)],
        inouts: Vec::new(),
        ..Default::default()
    };
    let module = json!({
        "ports":{"clk":{"bits":[2],"direction":"input"},"d":{"bits":[3],"direction":"input"},
            "en":{"bits":[4],"direction":"input"},"rst":{"bits":[5],"direction":"input"},
            "q":{"bits":[6,7],"direction":"output"}},
        "netnames":{"q":{"bits":[6,7],"attributes":{"init":"10"}}},
        "cells":{
            "registers":{"type":"$sdffe","parameters":{"CLK_POLARITY":"1","EN_POLARITY":"1","SRST_POLARITY":"1","SRST_VALUE":"01","WIDTH":"10"},
             "connections":{"D":[9,6],"Q":[6,7],"CLK":[2],"EN":[4],"SRST":[5]}},
            "a":{"type":"$mux","parameters":{"WIDTH":"1"},"connections":{"A":[8],"B":["0"],"S":[7],"Y":[9]}},
            "b":{"type":"$xor","parameters":{"A_WIDTH":"1","B_WIDTH":"1","Y_WIDTH":"1"},"connections":{"A":[6],"B":[3],"Y":[8]}}
        }
    });
    (module, ports)
}

#[test]
fn lut4_schedule_preserves_bit_order_and_requires_binary_tables() {
    let (mut m, ports) = fixture();
    m["cells"]["b"] = json!({
        "type":"$shiftx",
        "parameters":{"A_WIDTH":"10000","B_WIDTH":"100","Y_WIDTH":"1","A_SIGNED":"0","B_SIGNED":"0"},
        "connections":{"A":["1","1","0","1","0","1","0","0","1","0","0","1","0","1","1","0"],
                       "B":[3,4,5,6],"Y":[8]}
    });
    let model = Model::compile(&m, &ports, "clk", 0).unwrap();
    for i in 0..16 {
        let mut bits = model.bits.clone();
        for k in 0..4 {
            bits[k + 3] = (i >> k) & 1;
        }
        Model::evaluate(&model.schedule.ops, &mut bits);
        assert_eq!(bits[8], ((0x692bu16 >> i) & 1) as u8);
    }
    for (path, value) in [
        ("/cells/b/connections/A/2", json!("x")),
        ("/cells/b/connections/A/9", json!(3)),
        ("/cells/b/connections/B/1", json!("z")),
        ("/cells/b/connections/B/0", json!(8)),
        ("/cells/b/parameters/B_SIGNED", json!("1")),
        ("/cells/b/parameters/B_WIDTH", json!("11")),
    ] {
        let mut bad = m.clone();
        *bad.pointer_mut(path).unwrap() = value;
        assert!(Model::compile(&bad, &ports, "clk", 0).is_none(), "{path}");
    }
}

#[test]
fn case_equality_requires_driven_binary_operands() {
    let (mut m, ports) = fixture();
    m["cells"]["b"]["type"] = json!("$eqx");
    let mut model = Model::compile(&m, &ports, "clk", 0).unwrap();
    for a in 0..=1 {
        for b in 0..=1 {
            model.bits[6] = a;
            model.bits[3] = b;
            Model::evaluate(&model.schedule.ops, &mut model.bits);
            assert_eq!(model.bits[8], u8::from(a == b));
        }
    }
    for v in [json!(111), json!("x"), json!("z")] {
        m["cells"]["b"]["connections"]["A"] = json!([v]);
        assert!(Model::compile(&m, &ports, "clk", 0).is_none());
    }
}

#[test]
fn simultaneous_state_updates_reset_before_enable_and_bit_order() {
    let (m, p) = fixture();
    let mut model = Model::compile(&m, &p, "clk", 0).unwrap();
    for (input, expected) in [
        ("1100", [0, 1]),
        ("1101", [1, 0]),
        ("1010", [1, 1]),
        ("1110", [0, 1]),
        ("1010", [0, 0]),
        ("1110", [1, 0]),
    ] {
        model.tick(input.as_bytes(), 0).unwrap();
        assert_eq!(&model.bits[6..=7], &expected);
    }
}

#[test]
fn rejects_unknown_or_ambiguous_models() {
    let (m, p) = fixture();
    for (pointer, v) in [
        ("/netnames/q/attributes/init", json!("x0")),
        ("/netnames/q/attributes/init", json!("0")),
        ("/cells/a/connections/S/0", json!(9)),  // feedback
        ("/cells/a/connections/S/0", json!(2)),  // clock as data
        ("/cells/a/connections/A/0", json!(99)), // floating input
        ("/cells/a/connections/B/0", json!("x")),
        ("/cells/b/connections/Y/0", json!(3)), // two drivers
        ("/cells/b/connections/Y/0", json!(MAX_BITS)),
        ("/cells/b/type", json!("unsupported")),
        ("/cells/registers/parameters/CLK_POLARITY", json!("0")),
        ("/cells/registers/parameters/EN_POLARITY", json!("0")),
        ("/cells/registers/parameters/SRST_VALUE", json!("1x")),
        ("/cells/registers/connections/CLK/0", json!(3)),
        ("/ports/q/bits/0", json!(98)),
        ("/ports/q/bits/0", json!(2)),
        ("/ports/d/direction", json!("inout")),
    ] {
        let mut bad = m.clone();
        *bad.pointer_mut(pointer).unwrap() = v;
        assert!(Model::compile(&bad, &p, "clk", 0).is_none(), "{pointer}");
    }
}

#[test]
fn trace_checks_each_sample_and_rejects_incomplete_runs() {
    let (m, p) = fixture();
    let compare = |text: &str| {
        Model::compile(&m, &p, "clk", 10)
            .unwrap()
            .compare(text, || false)
    };
    let mut trace = String::new();
    for i in 0..CHECK_CYCLES {
        writeln!(
            trace,
            "FFTRACE {i} 1101 {}",
            if i < 26 {
                "11"
            } else if i == 26 {
                "xz"
            } else {
                "01"
            }
        )
        .unwrap();
    }
    trace.push_str("FFTRACE DONE\n");
    let ok = compare(&trace).unwrap();
    assert!(ok.contains("compared=3946 unknown=2 mismatches=0"));
    let bad = compare(&trace.replace("FFTRACE 27 1101 01", "FFTRACE 27 1101 10")).unwrap();
    assert!(bad.contains("MISMATCH cycle 27: q[0] RTL=0 post-route=1"));
    assert!(bad.contains("mismatches=2"));
    // The model always drives, so a 'z' that the source asks for is a difference. A net without a driver is not.
    let strict = |undriven: &[(&str, usize)]| {
        let ports = CheckPorts { floating: crate::engine::tristate::Floating::all_but(undriven), ..p.clone() };
        Model::compile(&m, &ports, "clk", 10).unwrap().compare(&trace, || false).unwrap()
    };
    let floats = strict(&[]);
    assert!(floats.contains("MISMATCH cycle 26: q[0] RTL=z post-route="), "{floats}");
    assert!(floats.contains("compared=3947 unknown=1 mismatches=1"), "{floats}");
    assert!(strict(&[("q", 0)]).contains("compared=3946 unknown=2 mismatches=0"));
    for changed in [
        trace.replace("FFTRACE 50 ", "FFTRACE 51 "),
        trace.replace("FFTRACE DONE", ""),
        trace.replace("1101", "0101"),
        trace.replace("1101", "1x01"),
        trace.replace("1101 01", "1101 011"),
        trace.clone() + "FFTRACE DONE\n",
        trace.clone() + "CHECK RESULT cycles=2000 compared=3948 unknown=0 mismatches=0\n",
    ] {
        assert!(compare(&changed).is_none());
    }
    assert!(Model::compile(&m, &p, "clk", 10)
        .unwrap()
        .compare(&trace, || true)
        .is_none());
}

#[test]
fn arithmetic_extends_signed_operands_and_wraps() {
    for signed in [false, true] {
        for multiply in [false, true] {
            let op = Word {
                a: vec![2, 3, 4],
                b: vec![5, 6],
                y: (7..12).collect(),
                signed,
                multiply,
            };
            for input in 0..32i32 {
                let mut bits = vec![0; 12];
                for i in 0..5 {
                    bits[i + 2] = ((input >> i) & 1) as u8;
                }
                let mut a = input & 7;
                let mut b = input >> 3;
                if signed && a >= 4 {
                    a -= 8;
                }
                if signed && b >= 2 {
                    b -= 4;
                }
                let result = if multiply { a * b } else { a + b };
                op.eval(&mut bits);
                for i in 0..5 {
                    assert_eq!(bits[i + 7], ((result >> i) & 1) as u8);
                }
            }
        }
    }
}

#[test]
fn constant_parallel_mux_ignores_only_proven_unselected_lanes() {
    let (mut m, p) = fixture();
    m["cells"]["a"] = json!({"type":"$pmux","parameters":{"WIDTH":"1","S_WIDTH":"10"},
                  "connections":{"A":["x"],"B":["x",8],"S":["0","1"],"Y":[9]}});
    let mut model = Model::compile(&m, &p, "clk", 0).unwrap();
    model.tick(b"1110", 0).unwrap();
    assert_eq!(&model.bits[6..8], &[1, 0]);
    for s in [
        json!(["1", "0"]),
        json!(["0", "0"]),
        json!(["1", "1"]),
        json!([3, "1"]),
    ] {
        m["cells"]["a"]["connections"]["S"] = s;
        assert!(Model::compile(&m, &p, "clk", 0).is_none());
    }
}

#[test]
fn outputs_settle_in_dependency_order_after_the_state_change() {
    let (mut m, p) = fixture();
    // q[0] is the D input of the first register. Reading its value from
    // before the edge would incorrectly report the newly stored Q.
    m["ports"]["q"]["bits"] = json!([9, 8]);
    let mut model = Model::compile(&m, &p, "clk", 0).unwrap();
    assert_eq!(model.schedule.settle.len(), 2);
    model.tick(b"1101", 0).unwrap();
    assert_eq!(&model.bits[6..10], &[1, 0, 0, 0]);
    model.tick(b"1110", 1).unwrap();
    assert_eq!(&model.bits[6..10], &[0, 1, 1, 0]);
    m["ports"]["q"]["bits"] = json!([8, 6]);
    let model = Model::compile(&m, &p, "clk", 0).unwrap();
    assert_eq!(model.schedule.settle.len(), 1);
}

#[test]
fn only_one_direct_startup_reset_can_be_asynchronous() {
    let (mut m, p) = fixture();
    m["cells"]["registers"] = json!({"type":"$adffe",
        "parameters":{"WIDTH":"10", "CLK_POLARITY":"1", "EN_POLARITY":"1",
                      "ARST_VALUE":"01", "ARST_POLARITY":"1"},
        "connections":{"CLK":[2],"ARST":[5],"EN":[4],"D":[9,6],"Q":[6,7]}});
    let mut model = Model::compile(&m, &p, "clk", 2).unwrap();
    model.tick(b"1101", 0).unwrap();
    assert_eq!(&model.bits[6..8], &[1, 0]);
    model.tick(b"1011", 1).unwrap();
    assert_eq!(&model.bits[6..8], &[1, 0]);
    model.tick(b"1010", 2).unwrap();
    assert_eq!(&model.bits[6..8], &[1, 1]);
    assert!(model.tick(b"1011", 3).is_none());
    assert!(Model::compile(&m, &p, "clk", 2)
        .unwrap()
        .tick(b"1100", 0)
        .is_none());
    assert!(Model::compile(&m, &p, "clk", 0).is_none());
    for (path, v) in [
        ("/cells/registers/parameters/ARST_POLARITY", json!("0")),
        ("/cells/registers/parameters/ARST_POLARITY", json!("10")),
        ("/cells/registers/parameters/ARST_VALUE", json!("x1")),
        ("/cells/registers/connections/ARST/0", json!(3)),
        ("/cells/registers/connections/ARST/0", json!(8)),
    ] {
        let mut bad = m.clone();
        *bad.pointer_mut(path).unwrap() = v;
        assert!(Model::compile(&bad, &p, "clk", 2).is_none(), "{path}");
    }
    m["netnames"]["extra"] = json!({"bits":[10],"attributes":{"init":"1"}});
    m["cells"]["extra"] = json!({"type":"$dff","parameters":{"WIDTH":"1","CLK_POLARITY":"1"},
        "connections":{"CLK":[2],"D":[6],"Q":[10]}});
    assert!(Model::compile(&m, &p, "clk", 2).is_none());
    m["cells"]["extra"]["type"] = json!("$adff");
    m["cells"]["extra"]["connections"]["ARST"] = json!([5]);
    m["cells"]["extra"]["parameters"]["ARST_VALUE"] = json!("1");
    m["cells"]["extra"]["parameters"]["ARST_POLARITY"] = json!("1");
    assert!(Model::compile(&m, &p, "clk", 2).is_some());
    m["cells"]["extra"]["connections"]["ARST"] = json!([3]);
    assert!(Model::compile(&m, &p, "clk", 2).is_none());
}

#[test]
fn source_filter_allows_only_simple_default_nettype_lines() {
    let dir = super::super::create_run_dir(&std::env::temp_dir(), "source_filter").unwrap();
    let path = dir.join("dut.v");
    for (line, ok) in [
        ("module dut; endmodule", true),
        (
            "  `default_nettype none\r\nmodule dut; endmodule\n`default_nettype wire",
            true,
        ),
        ("`include \"setup.v\"", false),
        ("`default_nettype wire `OTHER", false),
        ("`default_nettype none\n$finish;", false),
        ("$display(\"FFTRACE\");", false),
    ] {
        std::fs::write(&path, line).unwrap();
        assert_eq!(supported_source(&path), ok, "{line}");
    }
    std::fs::remove_dir_all(dir).unwrap();
}

#[test]
#[ignore = "requires the bundled Yosys and Icarus tools"]
fn clocked_matches_icarus_with_faults_and_unknown_bits() {
    use super::super::{check_tb_with_reset, create_run_dir, NativeToolchain};
    use std::fs;
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
    let tc = NativeToolchain::detect(root).unwrap();
    let dir = create_run_dir(&std::env::temp_dir(), "clocked_check").unwrap();
    let mut ports = CheckPorts {
        inputs: vec![
            ("clk".into(), 1),
            ("a".into(), 6),
            ("b".into(), 4),
            ("rst".into(), 1),
            ("ce".into(), 1),
        ],
        outputs: vec![("q".into(), 10), ("flag".into(), 1)],
        inouts: Vec::new(),
        ..Default::default()
    };
    let design = r#"
module dut(input clk, input signed [5:0] a, input signed [3:0] b, input rst, ce,
           output [9:0] q, output reg flag = 1'b1);
    reg [9:0] product = 10'h199;
    reg [9:0] sum = 10'h012;
    always @(posedge clk) begin
        if (rst) product <= 10'h301;
        else if (ce) product <= a * b;
        if (rst) sum <= 10'h240;
        else sum <= sum + product;
        flag <= ce ? sum[0] ^ product[4] : ~flag;
    end
    assign q = sum;
endmodule
"#;
    let async_design = r#"
`default_nettype none
module dut(input clk, input signed [5:0] a, input signed [3:0] b, input reset_n, ce,
           output [9:0] q, output flag);
    reg [9:0] product = 10'h199;
    reg [9:0] sum = 10'h012;
    always @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            product <= 10'h301;
            sum <= 10'h240;
        end else begin
            if (ce) product <= a * b;
            sum <= sum + product;
        end
    end
    assign q = sum ^ product;
    assign flag = ce ? sum[0] : product[4];
endmodule
"#;
    // Same form as the iCE40 gate model, including an input pad test
    // and a literal LUT indexed from its least significant bit.
    let lut_design = design
        .replace(
            "flag <= ce ? sum[0] ^ product[4] : ~flag;",
            "flag <= LUT[{ce === 1'b1, sum[0], product[4], flag}];",
        )
        .replace(
            "reg [9:0] product",
            "localparam [15:0] LUT = 16'h692b; reg [9:0] product",
        );
    for (design, reset_name, output, unknown) in [
        (
            lut_design.as_str(),
            "rst",
            "assign q = sum;",
            "assign q = {2'bxz, sum[7:0]};",
        ),
        (
            design,
            "rst",
            "assign q = sum;",
            "assign q = {2'bxz, sum[7:0]};",
        ),
        (
            async_design,
            "reset_n",
            "assign q = sum ^ product;",
            "assign q = {2'bxz, sum[7:0] ^ product[7:0]};",
        ),
    ] {
        ports.inputs[3].0 = reset_name.to_string();
        fs::write(dir.join("design.v"), design).unwrap();
        let script="read_verilog design.v; hierarchy -top dut; proc; opt -fast; clean -purge; rename -top __gate_dut; write_verilog -noattr gate_check.v; write_json gates.json";
        let yosys = tc
            .cmd(tc.synth.as_ref().unwrap())
            .current_dir(&dir)
            .args(["-q", "-p", script])
            .output()
            .unwrap();
        assert!(
            yosys.status.success(),
            "{}",
            String::from_utf8_lossy(&yosys.stderr)
        );
        let run = |gate: bool| {
            let tb = check_tb_with_reset(
                "dut",
                gate.then_some("__gate_dut"),
                &ports.inputs,
                &ports.outputs,
                "clk",
                CHECK_CYCLES,
                13,
                None,
                None,
                None,
            );
            fs::write(dir.join("tb.v"), tb).unwrap();
            let mut cmd = tc.cmd(tc.iverilog.as_ref().unwrap());
            cmd.current_dir(&dir).args([
                "-g2012",
                "-s",
                "__check_tb",
                "-o",
                "check.vvp",
                "rtl.v",
                "tb.v",
            ]);
            if gate {
                cmd.arg("gate_check.v");
            }
            let cc = cmd.output().unwrap();
            assert!(
                cc.status.success(),
                "{}",
                String::from_utf8_lossy(&cc.stderr)
            );
            let sim = tc
                .cmd(tc.vvp.as_ref().unwrap())
                .current_dir(&dir)
                .args(["-n", "check.vvp"])
                .output()
                .unwrap();
            assert!(sim.status.success());
            String::from_utf8(sim.stdout).unwrap()
        };
        for (from, to) in [
            ("sum + product", "sum + product"),
            ("sum + product", "sum - product"),
            ("if (ce)", "if (!ce)"),
            ("10'h301", "10'h300"),
            (output, unknown),
        ] {
            fs::write(dir.join("rtl.v"), design.replace(from, to)).unwrap();
            let mut model =
                Model::load(&dir.join("gates.json"), "__gate_dut", &ports, "clk", 13).unwrap();
            let trace = run(false);
            let result = model.compare(&trace, || false).unwrap();
            let reference = run(true);
            let expected = reference
                .lines()
                .filter(|l| l.starts_with("CHECK RESULT") || l.starts_with("MISMATCH"))
                .collect::<Vec<_>>()
                .join("\n");
            assert_eq!(result.trim(), expected, "{to}");
            if to.contains("xz") {
                assert!(result.contains("unknown=3942 mismatches=0"));
            } else {
                assert_eq!(result.ends_with("mismatches=0\n"), from == to, "{to}");
            }
        }
    }
    fs::remove_dir_all(dir).unwrap();
}
