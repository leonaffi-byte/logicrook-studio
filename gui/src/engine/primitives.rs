// SPDX-License-Identifier: MPL-2.0
//! Simulation libraries for hard IP that remains after Yosys flattens the logic.
//! Use the same behavioural models as the source-tree checks. Icarus treats
//! library modules as dependencies, so unused modules never become test tops.
use super::*;
use std::collections::BTreeSet;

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

/// The ports and parameters of the device cells that Icarus did not find in `log`, by cell name.
/// Names that no library has stay errors. The text comes from the Yosys cell libraries.
pub(super) fn cell_interfaces(share: &Path, log: &str, sources: &[&str]) -> BTreeMap<String, String> {
    let unknown: BTreeSet<&str> = log
        .lines()
        .filter_map(|line| line.split_once("Unknown module type: "))
        .map(|(_, name)| name.trim())
        .filter(|name| valid_identifier(name))
        .collect();
    let mut cells = BTreeMap::new();
    if unknown.is_empty() {
        return cells;
    }
    let libraries = cell_libraries(share);
    for name in unknown {
        // Families share names such as PLL. Take the cell that has the ports the design connects.
        let connected = connected_names(sources, name);
        let best = libraries
            .iter()
            .filter_map(|text| cell_interface(text, name))
            .map(|cell| (connected.iter().filter(|port| word_position(&cell, port).is_none()).count(), cell))
            .min_by_key(|(wrong, _)| *wrong);
        // A module of the project that is missing can have the name of a cell, such as ALU.
        if let Some((_, cell)) = best.filter(|(wrong, _)| wrong * 2 <= connected.len()) {
            cells.insert(name.to_owned(), cell);
        }
    }
    cells
}

fn cell_libraries(share: &Path) -> Vec<String> {
    let mut paths: Vec<PathBuf> = ["lattice", "ice40", "nexus", "gowin", "xilinx", "gatemate", "intel_alm/common"]
        .iter()
        .filter_map(|family| fs::read_dir(share.join("yosys").join(family)).ok())
        .flat_map(|files| files.flatten().map(|file| file.path()))
        .filter(|path| {
            let name = path.file_name().unwrap_or_default().to_string_lossy();
            ["_bb", "_sim", "_xtra", "cells_ff", "cells_io"].iter().any(|part| name.contains(part))
        })
        .collect();
    paths.sort();
    paths.iter().filter_map(|path| fs::read_to_string(path).ok()).collect()
}

/// Every `.name(` between the cell's name and the end of the statement.
fn connected_names<'a>(sources: &[&'a str], cell: &str) -> BTreeSet<&'a str> {
    let mut names = BTreeSet::new();
    for source in sources {
        let mut rest = *source;
        while let Some(at) = word_position(rest, cell) {
            rest = &rest[at + cell.len()..];
            let statement = &rest[..rest.find(';').unwrap_or(rest.len())];
            names.extend(statement.split('.').skip(1).filter_map(|part| {
                let end = part.find(|c: char| !c.is_ascii_alphanumeric() && c != '_')?;
                (end > 0 && part[end..].trim_start().starts_with('(')).then(|| &part[..end])
            }));
        }
    }
    names
}

fn word_position(text: &str, word: &str) -> Option<usize> {
    let part = |c: char| c.is_ascii_alphanumeric() || c == '_';
    text.match_indices(word)
        .map(|(at, _)| at)
        .find(|&at| !text[..at].ends_with(part) && !text[at + word.len()..].starts_with(part))
}

/// `module name (ports); parameters endmodule` without the behaviour.
fn cell_interface(library: &str, name: &str) -> Option<String> {
    let start = library.match_indices("module").map(|(at, word)| at + word.len()).find(|&at| {
        let tail = library[at..].trim_start();
        let whole = |after: &str| !after.starts_with(|c: char| c.is_ascii_alphanumeric() || c == '_');
        let commented = || library[..at].rsplit('\n').next().is_some_and(|line| line.contains("//"));
        tail.len() < library.len() - at && tail.strip_prefix(name).is_some_and(whole) && !commented()
    })?;
    let text = plain_verilog(&library[start..start + library[start..].find("endmodule")?]);
    let (header, body) = text.split_once(';')?;
    let mut cell = format!("`timescale 1ps / 1ps\nmodule{header};\n");
    let mut inside = "";
    for statement in body.split(';') {
        let mut statement = statement.trim_start();
        // The arguments of a function are not ports.
        if !inside.is_empty() {
            let Some((_, after)) = statement.split_once(inside) else { continue };
            (statement, inside) = (after.trim_start(), "");
        }
        match statement.split(|c: char| !c.is_ascii_alphanumeric()).next() {
            Some("function") => inside = "endfunction",
            Some("task") => inside = "endtask",
            Some("parameter" | "input" | "output" | "inout") => {
                cell.push_str(statement);
                cell.push_str(";\n");
            }
            _ => {}
        }
    }
    cell.push_str("endmodule\n");
    Some(cell)
}

/// Verilog without comments, attributes, compiler directives and macros.
fn plain_verilog(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(c) = rest.chars().next() {
        let until = |end: &str| rest.find(end).map_or(rest.len(), |i| i + end.len());
        let skip = if rest.starts_with("//") {
            rest.find('\n').unwrap_or(rest.len())
        } else if rest.starts_with("/*") {
            until("*/")
        } else if rest.starts_with("(*") && !rest.starts_with("(*)") {
            until("*)")
        } else if c == '`' {
            let word = rest[1..].find(|c: char| !c.is_ascii_alphanumeric() && c != '_').map_or(rest.len(), |i| i + 1);
            match &rest[1..word] {
                "ifdef" | "ifndef" | "else" | "elsif" | "endif" | "define" | "undef" | "include" => {
                    rest.find('\n').unwrap_or(rest.len())
                }
                // A default value: `ICE40_DEFAULT_ASSIGNMENT_V(16'h0).
                _ if rest[word..].starts_with('(') => until(")"),
                _ => word,
            }
        } else {
            out.push(c);
            c.len_utf8()
        };
        rest = &rest[skip..];
    }
    out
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
    fn a_cell_interface_keeps_ports_and_parameters_only() {
        let library = "// module RAM is below\n(* blackbox *)\nmodule RAMB(input A); endmodule\nmodule RAM #(parameter W = 4) (\n\
            \tinput [W-1:0] D `DEFAULT_V(4'h 0),\n\tinput CLK `DEFAULT_1, /* clock; edge */\n\toutput Q\n);\n\
            parameter INIT = \"X\";\n`ifdef SIM\nreg q;\n`endif\nfunction [3:0] f;\n  input [3:0] v;\n  f = v;\nendfunction\n\
            parameter [1:0] MODE = 2'b01;\nalways @(*) q = D[0];\nendmodule\nmodule OLD(P, Z); input P; output Z; endmodule\n";
        let squeezed = |name| cell_interface(library, name).unwrap().split_whitespace().collect::<Vec<_>>().join(" ");
        assert_eq!(squeezed("RAM"), "`timescale 1ps / 1ps module RAM #(parameter W = 4) ( input [W-1:0] D , input CLK , output Q ); \
            parameter INIT = \"X\"; parameter [1:0] MODE = 2'b01; endmodule");
        assert_eq!(squeezed("OLD"), "`timescale 1ps / 1ps module OLD(P, Z); input P; output Z; endmodule");
        assert!(cell_interface(library, "RA").is_none());
        let used = connected_names(&["RAMB x(.A(a));\nRAM #(.W(8)) r (.D(d.e), .Q (q)); assign z = s.CLK;"], "RAM");
        assert_eq!(used.into_iter().collect::<Vec<_>>(), ["D", "Q", "W"]);
    }

    #[test]
    #[ignore = "requires bundled Icarus and the vendor cell libraries"]
    fn lint_knows_the_cells_that_the_clocking_wizard_uses() {
        use crate::wizards::{generate_pll, solve_pll, Family, Hdl, PllConfig};
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        for family in [Family::Ice40, Family::Ecp5, Family::MachXo2] {
            for reset_port in [false, true] {
                let config = PllConfig {
                    family, name: "sys_pll".into(), fin_mhz: 25.0, fout_mhz: 100.0,
                    hdl: Hdl::Verilog, reset_port, ..Default::default()
                };
                let code = generate_pll(&config, &solve_pll(family, 25.0, 100.0)).unwrap();
                let lint = run_native_lint(&tc, root, vec![("sys_pll.v".into(), code.clone())]);
                assert!(lint.passed && lint.diagnostics.is_empty(), "{family:?}: {} {:?}", lint.summary, lint.diagnostics);
                // A wrong port, a misspelled cell and a real mistake stay errors.
                let wrong = code.replace(".LOCK(", ".LOCKED(");
                assert_ne!(wrong, code);
                let lint = run_native_lint(&tc, root, vec![("sys_pll.v".into(), wrong)]);
                assert!(!lint.passed && lint.diagnostics.iter().any(|d| d.message.contains("LOCKED")), "{:?}", lint.diagnostics);
                let typo = format!("{code}\nmodule top; EHXPLLX u(); endmodule\n");
                let lint = run_native_lint(&tc, root, vec![("sys_pll.v".into(), typo)]);
                assert!(!lint.passed);
                assert_eq!(lint.diagnostics.iter().filter(|d| d.is_error).count(), 1, "{:?}", lint.diagnostics);
                assert!(lint.diagnostics[0].message.contains("EHXPLLX"));
            }
        }
    }

    #[test]
    #[ignore = "requires bundled Icarus and the vendor cell libraries"]
    fn icarus_accepts_the_interface_of_every_device_cell() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let dir = new_run_dir("cells").unwrap();
        let mut count = 0;
        for (n, library) in cell_libraries(&tc.share_dir).iter().enumerate() {
            let names: BTreeSet<_> = plain_verilog(library)
                .split("endmodule")
                .filter_map(|text| {
                    let header = &text[word_position(text, "module")? + 6..];
                    let name = header.trim_start().split(|c: char| !c.is_ascii_alphanumeric() && c != '_').next()?;
                    valid_identifier(name).then(|| name.to_owned())
                })
                .collect();
            // Some files only include others.
            if names.is_empty() {
                continue;
            }
            let mut iv = tc.cmd(tc.iverilog.as_ref().unwrap());
            iv.args(["-g2012", "-Wall", "-t", "null"]);
            let mut text = String::new();
            for name in &names {
                let cell = cell_interface(library, name).unwrap_or_else(|| panic!("no interface for {name}"));
                assert!(!cell.contains('`') || cell.matches('`').count() == 1, "{cell}");
                text.push_str(&cell);
            }
            let file = dir.join(format!("{n}.v"));
            fs::write(&file, text).unwrap();
            iv.arg(file);
            let result = run_quiet(iv, None, Some(Duration::from_secs(60)));
            assert!(result.success() && result.output.trim().is_empty(), "{}", result.output);
            count += names.len();
        }
        assert!(count > 1000, "{count}");
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    #[ignore = "requires bundled Icarus and the vendor cell libraries"]
    fn lint_tells_the_cells_of_different_families_apart() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        for source in [
            // CrossLink-NX
            "OSCA #(.HF_CLK_DIV(\"8\")) u (.HFOUTEN(1'b1), .HFCLKOUT(o));",
            // Gowin GW5A
            "OSCA #(.FREQ_DIV(10)) u (.OSCOUT(o), .OSCEN(1'b1));",
            // MachXO2 and Gowin GW1N
            "OSCH #(.NOM_FREQ(\"2.08\")) u (.STDBY(1'b0), .OSC(o), .SEDSTDBY());",
            "OSCH #(.FREQ_DIV(96)) u (.OSCOUT(o));",
            // Gowin and 7-series
            "ODDR u (.Q0(o), .Q1(), .D0(1'b0), .D1(1'b1), .TX(1'b0), .CLK(1'b0));",
            "ODDR u (.Q(o), .C(1'b0), .CE(1'b1), .D1(1'b1), .D2(1'b0), .R(1'b0), .S(1'b0));",
            // iCE40 cells with default values in the port list
            "SB_IO #(.PIN_TYPE(6'b101001)) u (.PACKAGE_PIN(o), .OUTPUT_ENABLE(1'b1), .D_OUT_0(1'b1));",
            "wire [15:0] r; SB_RAM40_4K u (.RDATA(r), .RCLK(1'b0), .RADDR(11'd0)); assign o = r[0];",
        ] {
            let text = format!("module top(output o);\n  {source}\nendmodule\n");
            let lint = run_native_lint(&tc, root, vec![("top.v".into(), text)]);
            assert!(lint.passed && lint.diagnostics.is_empty(), "{source}: {} {:?}", lint.summary, lint.diagnostics);
        }
        // Gowin has an ALU too, but this one is a missing file of the project.
        let text = "module top(output [7:0] o);\n  ALU u (.a(8'd1), .b(8'd2), .op(2'd0), .result(o));\nendmodule\n";
        let lint = run_native_lint(&tc, root, vec![("top.v".into(), text.into())]);
        assert_eq!(lint.diagnostics.len(), 1, "{:?}", lint.diagnostics);
        assert!(lint.diagnostics[0].message.contains("Unknown module type: ALU"));
    }

    #[test]
    #[ignore = "requires bundled GHDL"]
    fn vhdl_lint_does_not_depend_on_the_file_names() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let files = |list: &[(&str, &str)]| list.iter().map(|(n, t)| (n.to_string(), t.to_string())).collect::<Vec<_>>();
        let sources = [
            ("a_tb.vhd", "library ieee;\nuse ieee.std_logic_1164.all;\nentity a_tb is end;\narchitecture sim of a_tb is\n  signal q : std_logic;\nbegin\n  dut: entity work.counter port map (q);\nend;\n"),
            ("counter.vhd", "library ieee;\nuse ieee.std_logic_1164.all;\nuse work.sizes.all;\nentity counter is port (q : out std_logic); end;\narchitecture rtl of counter is\n  constant n : natural := width;\nbegin\n  q <= '1';\nend;\n"),
            ("sizes.vhd", "package sizes is\n  constant width : natural := 8;\nend package;\n"),
        ];
        let lint = run_native_lint(&tc, root, files(&sources));
        assert!(lint.passed && lint.diagnostics.is_empty(), "{} {:?}", lint.summary, lint.diagnostics);
        // A unit that no file declares stays an error.
        let lint = run_native_lint(&tc, root, files(&sources[..2]));
        assert!(!lint.passed && lint.diagnostics.iter().any(|d| d.message.contains("sizes")), "{:?}", lint.diagnostics);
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
