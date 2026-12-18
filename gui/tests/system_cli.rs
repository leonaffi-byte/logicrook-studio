// SPDX-License-Identifier: MPL-2.0
//! `fpgaflow system` from the outside, without any external tool.
use fpgaflow_studio::{system::System, workspace::BOARD_PRESETS};
use std::{fs, path::PathBuf, process::Command};

struct Project(PathBuf);

impl Project {
    fn new(tag: &str) -> Self {
        let base = std::env::temp_dir().join(format!("ff system cli {tag} {}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let dir = base.join("my projekt ž");
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("design.cfg"), "DEVICE=iCE40HX8K\nPACKAGE=ct256\nTOP=demo\nFREQ=12\n").unwrap();
        System::new(BOARD_PRESETS.iter().find(|b| b.id == "ice40hx8k").unwrap()).unwrap().save(&dir).unwrap();
        Self(dir)
    }

    fn run(&self, args: &[&str]) -> (i32, String) {
        let out = Command::new(env!("CARGO_BIN_EXE_fpgaflow")).current_dir(&self.0).arg("system").args(args).output().unwrap();
        let text = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
        (out.status.code().unwrap(), text)
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(self.0.parent().unwrap());
    }
}

#[test]
fn bad_usage_is_refused() {
    let p = Project::new("usage");
    for (args, part) in [
        (&[][..], "use new, generate, compile, load or console"),
        (&["paint"], "use new, generate, compile, load or console"),
        (&["generate"], "give one project directory"),
        (&["generate", ".", "--force"], "unknown option"),
        (&["generate", "nowhere"], "system.json"),
        (&["compile", "nowhere"], "system.json"),
        (&["new", "ulx3s"], "give a board and a new directory"),
        (&["new", "icestick", "x"], "HX8K Breakout and the ULX3S"),
        (&["new", "ulx3s", "firmware2/x/y"], "Cannot create"),
        (&["compile", ".", "--cc", "no compiler here"], "no compiler here"),
        (&["load", "."], "--port"),
        (&["console", "."], "--port"),
        (&["console", ".", "--port", "x", "--console"], "unknown option"),
        (&["load", ".", "--port", "x", "--timeout", "3"], "--timeout needs --console"),
        (&["console", ".", "--port", "x", "--timeout", "-1"], "positive number"),
        (&["load", "nowhere", "--port", "x"], "system.json"),
        (&["console", "nowhere", "--port", "x"], "system.json"),
        (&["load", ".", "--port", "x", "--cc", "no compiler here"], "no compiler here"),
    ] {
        let (code, out) = p.run(args);
        assert_eq!(code, 2, "{args:?}: {out}");
        assert!(out.contains(part), "{args:?}: {out}");
    }
    assert_eq!(p.run(&["--help"]).0, 0);
}

#[test]
fn generate_keeps_edited_files() {
    let p = Project::new("generate");
    let (code, out) = p.run(&["generate", "."]);
    assert_eq!(code, 0, "{out}");
    assert!(out.contains("demo.v") && out.contains("demo.pcf"), "{out}");
    let (code, out) = p.run(&["generate", "."]);
    assert!(code == 0 && out.contains("up to date"), "{out}");
    let path = p.0.join("demo.v");
    let edited = fs::read_to_string(&path).unwrap() + "// mine\n";
    fs::write(&path, &edited).unwrap();
    let (code, out) = p.run(&["generate", "."]);
    assert!(code == 2 && out.contains("demo.v") && out.contains("--replace-edited"), "{out}");
    assert_eq!(fs::read_to_string(&path).unwrap(), edited);
    assert_eq!(p.run(&["generate", ".", "--replace-edited"]).0, 0);
    assert!(!fs::read_to_string(&path).unwrap().contains("// mine"));
}

#[test]
#[ignore = "needs a RISC-V compiler"]
fn compile_writes_the_program() {
    let p = Project::new("compile");
    let chosen = std::env::var_os("FPGAFLOW_RISCV_CC").and_then(|list| std::env::split_paths(&list).next());
    let compile = || match &chosen {
        Some(path) => p.run(&["compile", ".", "--cc", path.to_str().unwrap()]),
        None => p.run(&["compile", "."]),
    };
    fs::create_dir_all(p.0.join("firmware")).unwrap();
    fs::write(p.0.join("firmware/main.c"), "#include \"system.h\"\nint main(void) {\n    return gone;\n}\n").unwrap();
    let (code, out) = compile();
    assert!(code == 4 && out.contains("firmware/main.c:3:12: error: "), "{out}");
    assert!(!p.0.join("firmware.hex").exists());
    fs::write(p.0.join("firmware/main.c"), "#include \"system.h\"\nstatic volatile char big[7400];\nint main(void) { return big[key()]; }\n").unwrap();
    let (code, out) = compile();
    assert!(code == 0 && out.contains("of 8192 bytes") && out.contains("left for the stack"), "{out}");
    assert!(p.0.join("firmware.hex").exists());
}

#[test]
fn new_projects_are_complete() {
    let p = Project::new("new");
    for (board, extra) in [("ice40hx8k", None), ("ulx3s", Some("--empty"))] {
        let args = ["new", board, board].into_iter().chain(extra).collect::<Vec<_>>();
        let (code, out) = p.run(&args);
        assert!(code == 0 && out.contains("not been tested on a physical board"), "{out}");
        assert_eq!(p.0.join(board).join("firmware.hex").exists(), extra.is_none());
        assert!(p.0.join(board).join("firmware/main.c").exists());
        // An existing folder is left alone.
        assert_eq!(p.run(&args).0, 2);
    }
    let (code, out) = p.run(&["generate", "ulx3s"]);
    assert!(code == 0 && out.contains("up to date"), "{out}");
}

#[test]
fn missing_ports_are_reported() {
    let p = Project::new("port");
    assert_eq!(p.run(&["new", "ice40hx8k", "demo"]).0, 0);
    for command in ["load", "console"] {
        let (code, out) = p.run(&[command, "demo", "--port", "no such port"]);
        assert!(code == 1 && out.contains("Cannot open no such port"), "{out}");
    }
}
