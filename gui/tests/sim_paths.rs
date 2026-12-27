// SPDX-License-Identifier: MPL-2.0
//! `fpgaflow sim` runs the simulator in a folder of its own, so paths seen from the user's folder need care.
use std::{fs, path::Path, process::Command};

#[test]
fn a_test_bench_can_be_given_by_a_relative_path() {
    // `sim` starts only with the native tools. On Linux and macOS Icarus Verilog is installed separately.
    let bin = std::env::var_os("FPGAFLOW_TOOLCHAIN").map(|dir| Path::new(&dir).join("bin")).unwrap_or_default();
    let tool = |name: &str| bin.join(format!("{name}{}", std::env::consts::EXE_SUFFIX)).is_file();
    if !tool("fpgaflow-synth") || !tool("iverilog") && Command::new("iverilog").arg("-V").output().is_err() {
        eprintln!("skipped: needs FPGAFLOW_TOOLCHAIN and Icarus Verilog");
        return;
    }
    let dir = std::env::temp_dir().join(format!("fpgaflow_sim_paths_{}", std::process::id()));
    fs::create_dir_all(dir.join("s")).unwrap();
    fs::write(dir.join("s/dut.v"), "module dut(output y); assign y = 1; endmodule\n").unwrap();
    fs::write(
        dir.join("s/tb_x.v"),
        "module tb_x; wire y; dut d(y); initial begin #1 $display(\"PASS relative %b\", y); $finish; end endmodule\n",
    )
    .unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_fpgaflow"))
        .args(["sim", "s/dut.v", "--tb", "s/tb_x.v"])
        .current_dir(&dir)
        .output()
        .unwrap();
    let text = String::from_utf8_lossy(&out.stdout) + String::from_utf8_lossy(&out.stderr);
    assert!(out.status.success() && text.contains("PASS relative 1"), "{text}");
    fs::remove_dir_all(&dir).unwrap();
}
