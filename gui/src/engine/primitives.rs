// SPDX-License-Identifier: MPL-2.0
//! Simulation libraries for hard IP that remains after Yosys flattens the logic.
//! Use the same behavioural models as the source-tree checks. Icarus treats
//! library modules as dependencies, so unused modules never become test tops.
use super::*;

// Use an Icarus search library so the model is loaded only for an unresolved
// instance. Prepending cells_sim.v changes the user's timescale and macros.
pub(super) fn attach_mac(
    cmd: &mut Command,
    tc: &NativeToolchain,
    dir: &Path,
) -> std::io::Result<()> {
    let src = fs::read_to_string(tc.share_dir.join("yosys/ice40/cells_sim.v"))?;
    let missing = || std::io::Error::new(std::io::ErrorKind::InvalidData, "missing SB_MAC16 model");
    let start = src.find("\nmodule SB_MAC16 ").ok_or_else(missing)?;
    let (model, _) = src[start..].split_once("\nendmodule").ok_or_else(missing)?;
    let lib = dir.join(".ice40_models");
    fs::create_dir(&lib)?;
    fs::write(
        lib.join("SB_MAC16.v"),
        format!("`timescale 1ps / 1ps\n{model}\nendmodule\n"),
    )?;
    cmd.arg("-y").arg(lib);
    Ok(())
}

pub(super) fn attach(cmd: &mut Command, dir: &Path, design: &str) -> std::io::Result<()> {
    let mut library = |name: &str, text: &str| -> std::io::Result<()> {
        let path = dir.join(name);
        fs::write(&path, text)?;
        // All options must precede input files on the bundled Windows Icarus.
        cmd.arg("-l").arg(path);
        Ok(())
    };
    if design.contains("IBUFDS") {
        library("artix7_clock.v", include_str!("artix7/ibufds.v"))?;
    }
    if design.contains("NX_EBR") {
        library(
            "nexus_ebr.v",
            include_str!("../../../tools/nexus_ebr_sim.v"),
        )?;
    }
    if design.contains("ECP5_EBR") {
        library("ecp5_ebr.v", include_str!("../../../lib/ecp5/ebr_sim.v"))?;
    }
    if design.contains("MULT18X18D") {
        library("ecp5_mult.v", include_str!("../../../lib/ecp5/prim_sim.v"))?;
        library("ecp5_dsp.v", include_str!("../../../lib/ecp5/dsp_sim.v"))?;
    }
    if ["DP8KC", "PDPW8KC", "SP8KC", "FIFO8KB"]
        .iter()
        .any(|name| design.contains(name))
    {
        library(
            "machxo_prims.v",
            include_str!("../../../lib/machxo/prims_sim.v"),
        )?;
        library(
            "machxo_ebr.v",
            include_str!("../../../tools/machxo_ebr_sim.v"),
        )?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[ignore = "requires bundled Icarus and the iCE40 primitive library"]
    fn mac_lint_does_not_leak_timescales_or_replace_project_models() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let hip = include_str!("../../../designs/hip_mac_up5k/hip.v");
        for source in [
            hip.to_owned(),
            format!("`timescale 1ns/1ps\n{hip}"),
            "module SB_MAC16; endmodule\nmodule top; SB_MAC16 inst(); endmodule".to_owned(),
        ] {
            let result = run_native_lint(&tc, root, vec![("top.v".into(), source)]);
            assert!(
                result.passed && result.diagnostics.is_empty(),
                "{}",
                result.summary
            );
        }
    }

    #[test]
    #[ignore = "requires the bundled Yosys and Icarus tools"]
    fn flattened_luts_and_carry_match_four_state_pin_defaults() {
        check_flattened_cells(
            include_str!("../../testdata/lut_models.v"),
            &[false, true],
            "1024 combinations passed",
        );
    }

    #[test]
    #[ignore = "requires the bundled Yosys and Icarus tools"]
    fn machxo_distributed_ram_preserves_address_and_data_order() {
        check_flattened_cells(
            include_str!("../../testdata/machxo_dpram.v"),
            &[true],
            "MachXO RAM passed",
        );
    }

    fn check_flattened_cells(source: &str, families: &[bool], expected: &str) {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let dir = new_run_dir("lut_test").unwrap();
        fs::write(dir.join("io_stubs.v"), IO_STUBS_V).unwrap();
        fs::write(dir.join("test.v"), source).unwrap();
        let run = |mut command: Command| {
            command.current_dir(&dir);
            let result = run_quiet(command, None, Some(Duration::from_secs(20)));
            assert!(result.success(), "{}", result.output);
            result.output
        };
        for &machxo in families {
            let flag = if machxo { "-DFPGAFLOW_MACHXO" } else { "" };
            let mut synth = tc.cmd(tc.synth.as_ref().unwrap());
            synth.args(["-q", "-p", &format!(
                "read_verilog {flag} -DDUT io_stubs.v test.v; hierarchy -top cells; proc; flatten -noscopeinfo; opt -fast; opt_clean; clean -purge; write_verilog -noattr flat.v"
            )]);
            run(synth);
            let mut iv = tc.cmd(tc.iverilog.as_ref().unwrap());
            if machxo {
                iv.arg(flag);
            }
            iv.args(["-g2012", "-s", "test", "-o", "test.vvp", "test.v", "flat.v"]);
            run(iv);
            let mut vvp = tc.cmd(tc.vvp.as_ref().unwrap());
            vvp.args(["-n", "test.vvp"]);
            assert!(run(vvp).contains(expected));
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled Icarus"]
    fn ecp5_ram_distinguishes_collisions_from_later_reads() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let dir = new_run_dir("ecp5_ram").unwrap();
        let tb = include_str!("../../testdata/ecp5_ram.v");
        fs::write(dir.join("test.v"), tb).unwrap();
        fs::write(dir.join("io_stubs.v"), IO_STUBS_V).unwrap();
        let mut cmd = tc.cmd(tc.iverilog.as_ref().unwrap());
        cmd.current_dir(&dir)
            .args(["-g2012", "-s", "test", "-o", "test.vvp"]);
        // Load the library before any testbench timescale directive.
        attach(&mut cmd, &dir, tb).unwrap();
        cmd.args(["io_stubs.v", "test.v"]);
        let compile = run_quiet(cmd, None, Some(Duration::from_secs(10)));
        assert!(compile.success(), "{}", compile.output);
        let mut run = tc.cmd(tc.vvp.as_ref().unwrap());
        run.current_dir(&dir).args(["-n", "test.vvp"]);
        let sim = run_quiet(run, None, Some(Duration::from_secs(10)));
        assert!(
            sim.success() && sim.output.contains("RAM passed"),
            "{}",
            sim.output
        );
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled Icarus"]
    fn primitive_outputs_and_routed_multiplier_ties() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).expect("toolchain");
        let dir = new_run_dir("primitive_test").unwrap();
        let source = r#"
            module test;
                wire p, lo, hi, through, q;
                wire p0, p1, p11;
                MULT18X18D #(.A0MUX("0"), .A1MUX("1"), .B10MUX("1"), .B17MUX("0")) tied(
                    .A0(1'b1), .A1(1'b0), .B0(1'b1), .B10(1'b0), .B17(1'b1),
                    .P0(p0), .P1(p1), .P11(p11));
                MULT18X18D #(.C0MUX("0"), .C17MUX("1")) m(
                    .A0(1'b1), .B0(1'b1), .P0(p),
                    .C0(1'b1), .ROC0(lo), .C17(1'b0), .ROC17(hi), .C9(1'b1), .ROC9(through));
                reg clk = 0, we = 1;
                DP8KC ram(.CLKA(clk), .CEA(1'b1), .OCEA(1'b1), .WEA(we), .DIA0(1'b1), .DOA0(q));
                wire qa, qb;
                DP8KC #(.DATA_WIDTH_A(18), .DATA_WIDTH_B(18)) wide(
                    .CLKA(clk), .CLKB(clk), .CEA(we), .CEB(~we), .OCEB(1'b1),
                    .ADA0(1'b1), .ADA1(1'b1), .DIA0(1'b1), .DIB0(1'b1),
                    .DOA0(qa), .DOB0(qb));
                initial begin
                    #1 clk = 1;
                    #1 clk = 0; we = 0;
                    #1 clk = 1;
                    #1 if ({p,lo,hi,through,q} !== 5'b10111) $fatal(1, "incorrect primitive output");
                    if ({p11,p1,p0} !== 3'b110) $fatal(1, "incorrect tied multiplier operand");
                    if ({qa,qb} !== 2'b11) $fatal(1, "incorrect x18 RAM output");
                    $display("primitive test passed");
                end
            endmodule"#;
        fs::write(dir.join("test.v"), source).unwrap();
        let mut cmd = tc.cmd(tc.iverilog.as_ref().unwrap());
        cmd.current_dir(&dir)
            .args(["-g2012", "-s", "test", "-o", "test.vvp"]);
        attach(&mut cmd, &dir, source).unwrap();
        cmd.arg("test.v");
        let compile = run_quiet(cmd, None, Some(Duration::from_secs(10)));
        assert!(compile.success(), "{}", compile.output);
        let mut run = tc.cmd(tc.vvp.as_ref().unwrap());
        run.current_dir(&dir).args(["-n", "test.vvp"]);
        let sim = run_quiet(run, None, Some(Duration::from_secs(10)));
        assert!(
            sim.success() && sim.output.contains("primitive test passed"),
            "{}",
            sim.output
        );
        let _ = fs::remove_dir_all(dir);
    }
}
