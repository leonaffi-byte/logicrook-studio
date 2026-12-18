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
        (&[][..], "use generate"),
        (&["paint"], "use generate"),
        (&["generate"], "give one project directory"),
        (&["generate", ".", "--force"], "unknown option"),
        (&["generate", "nowhere"], "system.json"),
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
