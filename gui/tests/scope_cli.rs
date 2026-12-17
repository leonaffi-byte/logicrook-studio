// SPDX-License-Identifier: MPL-2.0
//! `fpgaflow scope` from the outside. Every refusal is made to happen before any port is opened.
use fpgaflow_studio::scope::settings::{Probe, Settings};
use fpgaflow_studio::workspace::{generate_project_files, ProjectLang, ProjectTemplate, BOARD_PRESETS};
use std::{fs, path::PathBuf, process::Command};

struct Project(PathBuf);

impl Project {
    fn new(tag: &str) -> Self {
        let base = std::env::temp_dir().join(format!("ff scope cli {tag} {}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let dir = base.join("my project");
        fs::create_dir_all(&dir).unwrap();
        let board = BOARD_PRESETS.iter().find(|b| b.id == "icestick").unwrap();
        for (name, text) in generate_project_files("demo", &board.target(), ProjectTemplate::Counter, ProjectLang::Verilog) {
            fs::write(dir.join(name), text).unwrap();
        }
        let probe = |name: &str, msb, trigger: &str| Probe { name: name.into(), msb, lsb: 0, trigger: trigger.into() };
        Settings {
            version: 1,
            board: Some("icestick".into()),
            pins: None,
            clock: "clk".into(),
            clock_hz: 12_000_000,
            depth: 256,
            pre: 0,
            take_uart: false,
            probes: vec![probe("count", 3, "xxxx"), probe("rst", 0, "r")],
        }
        .save(&dir)
        .unwrap();
        Self(dir)
    }

    fn run(&self, args: &[&str]) -> (i32, String) {
        let out = Command::new(env!("CARGO_BIN_EXE_fpgaflow")).current_dir(&self.0).arg("scope").args(args).output().unwrap();
        let text = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
        (out.status.code().unwrap(), text)
    }

    fn refuses(&self, args: &[&str], text: &str) {
        let (code, out) = self.run(args);
        assert_eq!(code, 2, "{args:?}: {out}");
        assert!(out.contains(text), "{args:?}: {out}");
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(self.0.parent().unwrap());
    }
}

#[test]
fn help_and_usage() {
    let p = Project::new("help");
    for args in [&["--help"][..], &["capture", "-h"]] {
        let (code, out) = p.run(args);
        assert_eq!(code, 0);
        assert!(out.contains("fpgaflow scope capture PROJECT") && out.contains("--trigger"), "{out}");
        assert!(out.contains("not been tested on a physical board"), "{out}");
    }
    p.refuses(&[], "signals, ports or capture");
    p.refuses(&["captures"], "signals, ports or capture");
    p.refuses(&["signals"], "project");
    p.refuses(&["ports", "extra"], "no arguments");
}

#[test]
fn capture_refuses_before_opening_a_port() {
    let p = Project::new("capture");
    let port = ["--port", "no such port"];
    let run = |extra: &[&str], text: &str| p.refuses(&[&["capture", "."], &port[..], extra].concat(), text);
    run(&[], "-o");
    run(&["-o", "x.csv"], ".ffs or .vcd");
    run(&["-o", "x.ffs", "--trigger", "cuont=1xxx"], "cuont");
    run(&["-o", "x.ffs", "--trigger", "count"], "NAME=PATTERN");
    run(&["-o", "x.ffs", "--trigger", "count=1"], "4 letters");
    run(&["-o", "x.ffs", "--trigger", "count=rxxx"], "single-bit");
    run(&["-o", "x.ffs", "--pre", "256"], "pre-trigger");
    run(&["-o", "x.ffs", "--timeout", "0"], "--timeout");
    run(&["-o", "x.ffs", "--raw", "y.bin"], "--raw");
    p.refuses(&["capture", ".", "-o", "x.ffs"], "--port");
    p.refuses(&["capture", ".", "--raw", "y.bin", "--now", "-o", "x.ffs"], "--raw");
    p.refuses(&["capture", "nowhere", "--port", "x", "-o", "x.ffs"], "scope.json");
    fs::write(p.0.join("old.vcd"), "keep me").unwrap();
    run(&["-o", "old.vcd"], "already exists");
    assert_eq!(fs::read_to_string(p.0.join("old.vcd")).unwrap(), "keep me");
    // With valid settings the port itself is the problem.
    let (code, out) = p.run(&["capture", ".", "--port", "no such port", "--trigger", "count=1x0x", "-o", "x.ffs"]);
    assert_eq!(code, 1, "{out}");
    assert!(out.contains("Cannot open no such port") && !out.contains(".."), "{out}");
    assert!(!p.0.join("x.ffs").exists());
}

#[test]
#[ignore = "requires the native toolchain"]
fn signals_of_a_project() {
    let p = Project::new("signals");
    let (code, out) = p.run(&["signals", "."]);
    assert_eq!(code, 0, "{out}");
    let line = out.lines().find(|l| l.starts_with("count ")).unwrap_or_else(|| panic!("{out}"));
    assert!(line.contains(":0]") && line.contains("clk") && line.contains(" demo.v:"), "{line}");
    let line = out.lines().find(|l| l.starts_with("clk ")).unwrap();
    assert!(line.contains("not checked"), "{line}");
    let (code, out) = p.run(&["signals", ".", "--json"]);
    assert_eq!(code, 0, "{out}");
    let json: serde_json::Value = serde_json::from_str(&out).unwrap();
    assert_eq!(json["top"], "demo");
    assert!(json["signals"].as_array().unwrap().iter().any(|s| s["name"] == "count" && s["clock"] == "clk"));
    fs::write(p.0.join("demo.v"), "module demo(input clk; endmodule").unwrap();
    p.refuses(&["signals", "."], "syntax error");
}
