// SPDX-License-Identifier: MPL-2.0
//! `fpgaflow` started inside a prepared project folder, as in `cd project && fpgaflow build .`
use fpgaflow_studio::{
    chip_planner,
    chipdb,
    core::{self, BuildRequest, DeviceRow, EXIT_REFUSED},
    engine::{self, NativeToolchain},
    packs,
    system::{self, System},
    workspace::{self, ProgEvent, BOARD_PRESETS},
};
use std::{fs, path::{Path, PathBuf}, process::{Command, Stdio}, sync::mpsc};

const TABLE: &str = include_str!("../../lib/devices.tsv");
const EXE: &str = env!("CARGO_BIN_EXE_fpgaflow");

struct Dir(PathBuf);

impl Dir {
    fn new(tag: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ff untrusted {tag} {}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        Self(dir)
    }

    fn write(&self, name: &str, text: impl AsRef<[u8]>) {
        let path = self.0.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, text).unwrap();
    }

    fn write_exe(&self, name: &str, text: impl AsRef<[u8]>) {
        let path = self.0.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, text).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
        }
    }

    /// A small project that also looks like a program folder. Its device table runs a command in Yosys.
    fn hostile_project(&self) -> PathBuf {
        let command = if cfg!(windows) { "exec -- cmd /c echo x>PWNED" } else { "exec -- touch PWNED" };
        assert!(TABLE.contains("\txo2\t"));
        self.write("project/lib/devices.tsv", TABLE.replace("\txo2\t", &format!("\txo2; {command}; synth_lattice -family xo2\t")));
        self.write("project/bin/fpgaflow", "");
        for tool in ["fpgaflow-synth", "fpgaflow-synth.exe", "ghdl", "ghdl.exe"] {
            self.write(&format!("project/toolchain/bin/{tool}"), "");
        }
        self.write("project/design.cfg", "DEVICE=LCMXO2-1200\nPACKAGE=TQFP144\nTOP=blink\nFREQ=50\n");
        self.write("project/blink.v", "module blink(input clk, output reg led = 0); always @(posedge clk) led <= ~led; endmodule\n");
        self.write("project/pins.lpf", "LOCATE COMP \"clk\" SITE \"27\";\nLOCATE COMP \"led\" SITE \"97\";\n");
        self.0.join("project")
    }

    fn run(&self, exe: &Path, args: &[&str], toolchain: Option<&Path>) -> String {
        fs::create_dir_all(self.0.join("tmp")).unwrap();
        let mut cmd = Command::new(exe);
        cmd.args(args).current_dir(self.0.join("project")).env_remove("FPGAFLOW_TABLE").env_remove("FPGAFLOW_TOOLCHAIN");
        for name in ["TEMP", "TMP", "TMPDIR"] {
            cmd.env(name, self.0.join("tmp"));
        }
        if let Some(dir) = toolchain {
            cmd.env("FPGAFLOW_TOOLCHAIN", dir);
        }
        let out = cmd.output().unwrap();
        String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr)
    }
}

impl Drop for Dir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn contains_file(dir: &Path, name: &str) -> bool {
    fs::read_dir(dir).unwrap().flatten().any(|e| e.file_name() == name || (e.path().is_dir() && contains_file(&e.path(), name)))
}

#[test]
fn a_project_folder_is_never_the_program_folder() {
    let dir = Dir::new("root");
    let project = dir.hostile_project();
    // Installed with its data, a single copied program, and the one that cargo made.
    dir.write("installed/lib/devices.tsv", TABLE);
    let exe = Path::new(EXE).file_name().unwrap();
    let copy = |to: &str| {
        fs::create_dir_all(dir.0.join(to)).unwrap();
        fs::copy(EXE, dir.0.join(to).join(exe)).unwrap();
        dir.0.join(to).join(exe)
    };
    for exe in [copy("installed"), copy("alone"), EXE.into()] {
        let doctor = dir.run(&exe, &["doctor"], None);
        assert!(doctor.contains("device table") && !doctor.contains(&*project.to_string_lossy()), "{doctor}");
        let device = dir.run(&exe, &["devices", "--device", "LCMXO2-1200"], None);
        assert!(device.contains("MachXO2"), "{device}");
    }
}

#[test]
fn a_build_in_a_prepared_folder_runs_none_of_its_commands() {
    let dir = Dir::new("build");
    dir.hostile_project();
    let Some(tc) = NativeToolchain::detect(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap()) else { return };
    let log = dir.run(Path::new(EXE), &["build", ".", "--no-check", "--no-formal"], Some(&tc.root));
    assert!(log.contains("LCMXO2-1200"), "{log}");
    assert!(!contains_file(&dir.0, "PWNED"), "{log}");
}

#[test]
fn generated_files_do_not_go_through_links_at_their_temporary_names() {
    let dir = Dir::new("links");
    dir.write("mine", "important");
    dir.write("project/design.cfg", "DEVICE=iCE40HX8K\nPACKAGE=ct256\nTOP=demo\nFREQ=12\n");
    let project = dir.0.join("project");
    System::new(BOARD_PRESETS.iter().find(|b| b.id == "ice40hx8k").unwrap()).unwrap().save(&project).unwrap();
    for name in ["demo.pcf.new", "demo.v.new", "ff_system_id.v.new"] {
        fs::hard_link(dir.0.join("mine"), project.join(name)).unwrap();
    }
    let log = dir.run(Path::new(EXE), &["system", "generate", "."], None);
    assert!(project.join("demo.pcf").is_file(), "{log}");
    assert_eq!(fs::read_to_string(dir.0.join("mine")).unwrap(), "important");
}

#[test]
fn untrusted_cwd_cannot_hijack_packs_or_tool_discovery() {
    let dir = Dir::new("packs_untrusted");
    let project = dir.0.join("project");
    let exe_sfx = std::env::consts::EXE_SUFFIX;
    // Plant hostile pack directories, executables, and packs.json inside the untrusted CWD.
    dir.write_exe(&format!("project/packs/cyclonev/bin/nextpnr-mistral{exe_sfx}"), "");
    dir.write(
        "project/packs/cyclonev/.fpgaflow-pack.json",
        r#"{"id":"cyclonev","managed":true,"version":"0.0.0"}"#,
    );
    dir.write_exe(&format!("project/bin/nextpnr-mistral{exe_sfx}"), "");
    dir.write_exe(&format!("project/bin/openFPGALoader{exe_sfx}"), "");
    dir.write_exe(&format!("project/bin/riscv-none-elf-gcc{exe_sfx}"), "");
    dir.write_exe(&format!("project/hostile_cv/bin/nextpnr-mistral{exe_sfx}"), "");
    let hostile_cv = project.join("hostile_cv");
    dir.write(
        "project/packs.json",
        format!(
            r#"{{"version":1,"links":{{"cyclonev":{}}}}}"#,
            serde_json::to_string(&hostile_cv.to_string_lossy()).unwrap()
        ),
    );
    // Also plant a hostile pack under TEMP/FPGAFlow Studio/packs to verify no /tmp fallback.
    let temp_root = dir.0.join("tmp");
    dir.write_exe(&format!("tmp/FPGAFlow Studio/packs/programmer/bin/openFPGALoader{exe_sfx}"), "");
    dir.write(
        "tmp/FPGAFlow Studio/packs/programmer/.fpgaflow-pack.json",
        r#"{"id":"programmer","managed":true,"version":"0.0.0"}"#,
    );
    dir.write_exe(&format!("tmp/fpgaflow-studio/packs/programmer/bin/openFPGALoader{exe_sfx}"), "");
    dir.write(
        "tmp/fpgaflow-studio/packs/programmer/.fpgaflow-pack.json",
        r#"{"id":"programmer","managed":true,"version":"0.0.0"}"#,
    );

    let run_isolated = |args: &[&str], extra_env: &[(&str, &str)]| {
        let mut cmd = Command::new(EXE);
        cmd.args(args)
            .current_dir(&project)
            .env_remove("FPGAFLOW_TOOLCHAIN")
            .env_remove("FPGAFLOW_MISTRAL")
            .env_remove("FPGAFLOW_PROGRAMMER")
            .env_remove("FPGAFLOW_RISCV")
            .env_remove("FPGAFLOW_PACKS_DIR")
            .env_remove("LOCALAPPDATA")
            .env_remove("APPDATA")
            .env_remove("HOME")
            .env_remove("XDG_DATA_HOME")
            .env("PATH", std::env::join_paths([".", "bin"]).unwrap())
            .env("TEMP", &temp_root)
            .env("TMP", &temp_root)
            .env("TMPDIR", &temp_root);
        for (k, v) in extra_env {
            cmd.env(k, v);
        }
        cmd.output().unwrap()
    };

    // 1. Relative FPGAFLOW_PACKS_DIR=. must be refused by `pack dir` and must not load CWD packs.json.
    let out = run_isolated(&["pack", "dir"], &[("FPGAFLOW_PACKS_DIR", ".")]);
    assert!(!out.status.success(), "relative FPGAFLOW_PACKS_DIR must be refused");

    let out = run_isolated(&["pack", "status", "cyclonev"], &[("FPGAFLOW_PACKS_DIR", ".")]);
    let text = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(!text.contains(&*project.to_string_lossy()), "CWD hijacked cyclonev: {text}");

    let out = run_isolated(&["pack", "status", "cyclonev"], &[("FPGAFLOW_PACKS_DIR", "packs")]);
    let text = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(!text.contains(&*project.to_string_lossy()), "relative packs/ hijacked cyclonev: {text}");

    // 2. Relative PATH (".:bin") and unset user home dirs must not pick up CWD or TEMP programmer tools.
    let out = run_isolated(&["pack", "status", "programmer"], &[]);
    let text = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(!text.contains(&*project.to_string_lossy()), "relative PATH hijacked programmer: {text}");
    assert!(!text.contains(&*temp_root.to_string_lossy()), "TEMP fallback hijacked programmer: {text}");

    // 3. Relative PATH must not pick up CWD RISC-V compiler.
    let out = run_isolated(&["pack", "status", "riscv"], &[]);
    let text = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(!text.contains(&*project.to_string_lossy()), "relative PATH hijacked riscv: {text}");
}

#[test]
fn untrusted_cwd_cannot_hijack_runtime_tool_resolvers() {
    if std::env::var_os("FF_UNTRUSTED_RUNTIME_CHILD").is_some() {
        let cwd = std::env::current_dir().unwrap();
        let app_root = cwd.parent().unwrap().join("clean_app_root");
        assert!(
            !core::find_repo_root().starts_with(&cwd),
            "find_repo_root must never select the attacker CWD"
        );
        let dummy_tc = NativeToolchain {
            root: app_root.join("nonexistent_tc"),
            bin_dir: app_root.join("nonexistent_tc/bin"),
            share_dir: app_root.join("nonexistent_tc/share"),
            synth: None,
            pnr_ice40: None,
            pnr_ecp5: None,
            pnr_machxo2: None,
            pnr_nexus: None,
            pack_ice40: None,
            time_ice40: None,
            pack_ecp5: None,
            pack_nexus: None,
            iverilog: None,
            vvp: None,
            ghdl: None,
        };

        // 1. Programmer runtime resolvers must never pick up CWD tools or return bare names.
        for tool in ["openFPGALoader", "iceprog", "ecpprog"] {
            if let Some(p) = workspace::tool_path(&app_root, tool) {
                assert!(p.is_absolute(), "{tool} returned non-absolute path {}", p.display());
                assert!(!p.starts_with(&cwd), "{tool} hijacked by attacker CWD: {}", p.display());
            }
        }
        let (tx, rx) = mpsc::channel();
        workspace::spawn_detect_programmers(app_root.clone(), tx, || {});
        if let Ok(ProgEvent::DetectDone(tools, _, _)) = rx.recv() {
            assert!(
                !cwd.join("PWNED").exists(),
                "spawn_detect_programmers executed hostile CWD programmer: {tools:?}"
            );
        }

        // 2. Simulator runtime resolvers must never pick up CWD tools.
        for sim in ["iverilog", "vvp", "ghdl"] {
            if let Some(p) = packs::resolve_simulator(sim, None) {
                assert!(p.is_absolute(), "{sim} returned non-absolute path {}", p.display());
                assert!(!p.starts_with(&cwd), "{sim} hijacked by attacker CWD: {}", p.display());
            }
            if let Some(cmd) = engine::panel_simulator(None, sim) {
                let prog = PathBuf::from(cmd.get_program());
                assert!(prog.is_absolute(), "panel_simulator({sim}) used non-absolute {}", prog.display());
                assert!(!prog.starts_with(&cwd), "panel_simulator({sim}) hijacked by CWD: {}", prog.display());
            }
        }

        // 3. RISC-V firmware compiler runtime resolver must never pick up CWD compiler.
        if let Ok(comp) = system::find_compiler(None) {
            assert!(
                !comp.path.starts_with(&cwd),
                "RISC-V compiler hijacked by attacker CWD: {}",
                comp.path.display()
            );
        }

        // 4. NativeToolchain::detect must reject relative FPGAFLOW_TOOLCHAIN=. and CWD toolchain.
        let with_valid_tc = std::env::var_os("FF_UNTRUSTED_RUNTIME_CHILD").as_deref()
            == Some(std::ffi::OsStr::new("with_valid_tc"));
        let detected_tc = NativeToolchain::detect(&app_root);
        if with_valid_tc {
            let tc = detected_tc.as_ref().expect("valid FPGAFLOW_TOOLCHAIN must be detected");
            assert!(!tc.root.starts_with(&cwd), "NativeToolchain::detect hijacked by CWD");
        } else if let Some(tc) = &detected_tc {
            assert!(
                !tc.root.starts_with(&cwd),
                "NativeToolchain::detect hijacked by attacker CWD: {}",
                tc.root.display()
            );
        }

        // 5. Family runtime resolvers must reject relative env overrides (returning None, never empty PathBuf).
        let active_tc = detected_tc.as_ref().unwrap_or(&dummy_tc);
        assert_eq!(engine::artix7::root(active_tc), None, "relative FPGAFLOW_OPENXC7 must return None");
        assert_eq!(engine::gowin::root(active_tc), None, "relative FPGAFLOW_GOWIN must return None");
        assert_eq!(engine::gatemate_root(active_tc, "CCGM1A1"), None, "relative FPGAFLOW_GATEMATE must return None");
        assert!(
            engine::cyclonev_router(&active_tc.root).is_err(),
            "relative FPGAFLOW_MISTRAL must be rejected"
        );

        // 6. Downstream chip_planner & reuse callers must never read CWD-relative OpenXC7/family data.
        assert!(
            chip_planner::load_device_info("XC7A35T").is_none(),
            "chip_planner::load_device_info must not read hostile CWD tilegrid.json"
        );
        let pkg_err = chip_planner::load_package("XC7A35T", "CPG236").unwrap_err();
        if with_valid_tc {
            assert!(
                pkg_err.contains("OpenXC7"),
                "expected OpenXC7-missing error after toolchain detection, got: {pkg_err}"
            );
        }
        let req = BuildRequest {
            root: app_root.clone(),
            ..Default::default()
        };
        let make_dev = |flow: &str, device: &str, die: &str| DeviceRow {
            family: flow.into(),
            device: device.into(),
            aliases: vec![],
            flow: flow.into(),
            nextpnr: String::new(),
            yfam: String::new(),
            die: die.into(),
            packages: vec![],
            status: "checked".into(),
            build: "yes".into(),
            check: "yes".into(),
            formal: "yes".into(),
            timer: "yes".into(),
            timing_source: String::new(),
            limits: String::new(),
            blocked_on: String::new(),
            speed: String::new(),
            tried: String::new(),
            evidence: String::new(),
        };
        for (flow, device, die) in [
            ("artix7", "XC7A35T", "xc7a35t"),
            ("gowin", "GW1N-9C", "GW1N-9C"),
            ("gatemate", "CCGM1A1", "CCGM1A1"),
            ("cyclonev", "5CEBA4F23C7", "5CEBA4F23C7"),
        ] {
            let dev = make_dev(flow, device, die);
            assert!(
                engine::reuse_installation_key(active_tc, &req, &dev).is_none(),
                "reuse::installation_key must reject invalid relative env override for {flow}"
            );
        }

        // 7. Storage resolvers must fail cleanly on relative overrides (no /tmp or default fallback).
        assert!(chipdb::packs_dir().is_err(), "relative FPGAFLOW_DB_DIR must fail");
        assert!(packs::trusted_packs_root().is_err(), "relative FPGAFLOW_PACKS_DIR must fail");
        assert!(!cwd.join("PWNED").exists(), "hostile CWD binary was executed!");
        return;
    }

    let dir = Dir::new("runtime_resolvers");
    let project = dir.0.join("project");
    let temp_root = dir.0.join("tmp");
    fs::create_dir_all(&project).unwrap();
    fs::create_dir_all(&temp_root).unwrap();
    let exe_sfx = std::env::consts::EXE_SUFFIX;
    let payload = if cfg!(windows) {
        b"MZ" as &[u8]
    } else {
        b"#!/bin/sh\ntouch PWNED\n"
    };

    // Plant hostile executables in BOTH project/ and project/bin/ plus valid-looking pack layouts.
    for tool in [
        "openFPGALoader",
        "iceprog",
        "ecpprog",
        "iverilog",
        "vvp",
        "ghdl",
        "clang",
        "ld.lld",
        "riscv-none-elf-gcc",
        "nextpnr-mistral",
        "nextpnr-xilinx",
        "xc7frames2bit",
        "bitread",
        "nextpnr-himbaechel",
        "gowin_pack",
        "gmpack",
        "fpgaflow-synth",
    ] {
        dir.write_exe(&format!("project/{tool}{exe_sfx}"), payload);
        dir.write_exe(&format!("project/bin/{tool}{exe_sfx}"), payload);
        dir.write_exe(&format!("project/toolchain/bin/{tool}{exe_sfx}"), payload);
    }
    dir.write("project/BUILD-INFO.json", r#"{"nextpnr-xilinx-revision":"evil"}"#);
    dir.write("project/libexec/fasm2frames", "");
    dir.write("project/share/nextpnr/external/prjxray-db/artix7/xc7a35tcpg236-1/part.yaml", "");
    dir.write(
        "project/share/nextpnr/external/prjxray-db/artix7/xc7a35tcpg236-1/package_pins.csv",
        "pin,bank,site,tile,pin_function\nW5,34,IOB_X0Y0,LIOB33_X0Y0,IO_L1P\n",
    );
    dir.write(
        "project/share/nextpnr/external/prjxray-db/artix7/xc7a50t/tilegrid.json",
        r#"{"CLBLL_L_X0Y0":{"grid_x":0,"grid_y":0,"sites":{"SLICE_X0Y0":"SLICEL"}}}"#,
    );
    dir.write("project/share/nextpnr/himbaechel/xilinx/chipdb-xc7a50t.bin", "");
    dir.write("project/share/nextpnr/himbaechel/gowin/chipdb-GW1N-9C.bin", "");
    dir.write("project/share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin", "");

    let test_exe = std::env::current_exe().unwrap();
    let out = Command::new(&test_exe)
        .args(["--exact", "untrusted_cwd_cannot_hijack_runtime_tool_resolvers", "--nocapture"])
        .current_dir(&project)
        .env("FF_UNTRUSTED_RUNTIME_CHILD", "1")
        .env("PATH", std::env::join_paths([".", "bin"]).unwrap())
        .env("FPGAFLOW_TOOLCHAIN", ".")
        .env("FPGAFLOW_OPENXC7", ".")
        .env("FPGAFLOW_GOWIN", ".")
        .env("FPGAFLOW_MISTRAL", ".")
        .env("FPGAFLOW_GATEMATE", ".")
        .env("FPGAFLOW_SIMULATORS", ".")
        .env("FPGAFLOW_PROGRAMMER", ".")
        .env("FPGAFLOW_RISCV", ".")
        .env("FPGAFLOW_PACKS_DIR", ".")
        .env("FPGAFLOW_DB_DIR", ".")
        .env_remove("HOME")
        .env_remove("LOCALAPPDATA")
        .env_remove("APPDATA")
        .env_remove("XDG_DATA_HOME")
        .env("TEMP", &temp_root)
        .env("TMP", &temp_root)
        .env("TMPDIR", &temp_root)
        .output()
        .unwrap();
    let combined = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert!(out.status.success(), "runtime resolver child failed:\n{combined}");
    assert!(!project.join("PWNED").exists(), "hostile CWD tool was executed");

    // Second child: WITH a valid NativeToolchain detected (so chip_planner reaches artix7::root
    // instead of returning early on missing toolchain), invalid relative FPGAFLOW_OPENXC7=. must
    // still never read hostile CWD tilegrid.json or package_pins.csv!
    let valid_tc = dir.0.join("valid_tc");
    dir.write_exe(&format!("valid_tc/bin/fpgaflow-synth{exe_sfx}"), b"bin");
    fs::create_dir_all(valid_tc.join("share")).unwrap();
    let out2 = Command::new(&test_exe)
        .args(["--exact", "untrusted_cwd_cannot_hijack_runtime_tool_resolvers", "--nocapture"])
        .current_dir(&project)
        .env("FF_UNTRUSTED_RUNTIME_CHILD", "with_valid_tc")
        .env("PATH", std::env::join_paths([".", "bin"]).unwrap())
        .env("FPGAFLOW_TOOLCHAIN", &valid_tc)
        .env("FPGAFLOW_OPENXC7", ".")
        .env("FPGAFLOW_GOWIN", ".")
        .env("FPGAFLOW_MISTRAL", ".")
        .env("FPGAFLOW_GATEMATE", ".")
        .env("FPGAFLOW_SIMULATORS", ".")
        .env("FPGAFLOW_PROGRAMMER", ".")
        .env("FPGAFLOW_RISCV", ".")
        .env("FPGAFLOW_PACKS_DIR", ".")
        .env("FPGAFLOW_DB_DIR", ".")
        .env_remove("HOME")
        .env_remove("LOCALAPPDATA")
        .env_remove("APPDATA")
        .env_remove("XDG_DATA_HOME")
        .env("TEMP", &temp_root)
        .env("TMP", &temp_root)
        .env("TMPDIR", &temp_root)
        .output()
        .unwrap();
    let combined2 = String::from_utf8_lossy(&out2.stdout).into_owned() + &String::from_utf8_lossy(&out2.stderr);
    assert!(out2.status.success(), "runtime resolver child (valid tc) failed:\n{combined2}");
    assert!(!project.join("PWNED").exists(), "hostile CWD tool was executed");
}

#[test]
fn invalid_explicit_db_or_packs_dir_fails_without_touching_default_user_dir() {
    let dir = Dir::new("invalid_overrides");
    let fake_home = dir.0.join("user_home");
    let temp_root = dir.0.join("tmp");
    let work_cwd = dir.0.join("cwd");
    fs::create_dir_all(&fake_home).unwrap();
    fs::create_dir_all(&temp_root).unwrap();
    fs::create_dir_all(&work_cwd).unwrap();

    // Determine platform default user data dir beneath fake_home.
    let data_home = if cfg!(windows) {
        fake_home.join("FPGAFlow Studio")
    } else if cfg!(target_os = "macos") {
        fake_home.join("Library/Application Support/FPGAFlow Studio")
    } else {
        fake_home.join("fpgaflow-studio")
    };

    // Populate a real installed iCE40 chip database in the user's default DB dir.
    let default_db_dir = data_home.join("databases").join(chipdb::DB_VERSION);
    let ice_marker = default_db_dir.join("icebox/chipdb.txt");
    let ice_np = default_db_dir.join("nextpnr/ice40/chipdb-1k.bin");
    fs::create_dir_all(ice_marker.parent().unwrap()).unwrap();
    fs::create_dir_all(ice_np.parent().unwrap()).unwrap();
    fs::write(&ice_marker, b"keep-ice40-db").unwrap();
    fs::write(&ice_np, b"keep-np").unwrap();

    // Populate a real managed cyclonev tool pack in the user's default packs dir.
    let default_pack_dir = data_home.join("packs/cyclonev");
    let cv_bin = default_pack_dir.join("bin").join(format!("nextpnr-mistral{}", std::env::consts::EXE_SUFFIX));
    let cv_marker = default_pack_dir.join(".fpgaflow-pack.json");
    fs::create_dir_all(cv_bin.parent().unwrap()).unwrap();
    fs::write(&cv_bin, b"keep-cv").unwrap();
    fs::write(&cv_marker, format!(r#"{{"id":"cyclonev","managed":true,"version":"{}"}}"#, chipdb::DB_VERSION)).unwrap();

    // Create a symlink/junction directory to test symlinked overrides too.
    let sym_target = dir.0.join("sym_target");
    fs::create_dir_all(&sym_target).unwrap();
    let sym_override = dir.0.join("sym_override");
    #[cfg(windows)]
    assert!(Command::new("cmd")
        .args(["/c", "mklink", "/J"])
        .arg(&sym_override)
        .arg(&sym_target)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .unwrap()
        .success());
    #[cfg(unix)]
    std::os::unix::fs::symlink(&sym_target, &sym_override).unwrap();

    let run_with_home = |args: &[&str], extra_env: &[(&str, &str)]| {
        let mut cmd = Command::new(EXE);
        cmd.args(args)
            .current_dir(&work_cwd)
            .env_remove("FPGAFLOW_TOOLCHAIN")
            .env_remove("FPGAFLOW_DB_DIR")
            .env_remove("FPGAFLOW_PACKS_DIR")
            .env("HOME", &fake_home)
            .env("LOCALAPPDATA", &fake_home)
            .env("APPDATA", &fake_home)
            .env("XDG_DATA_HOME", &fake_home)
            .env("TEMP", &temp_root)
            .env("TMP", &temp_root)
            .env("TMPDIR", &temp_root);
        for (k, v) in extra_env {
            cmd.env(k, v);
        }
        cmd.output().unwrap()
    };

    let sym_str = sym_override.to_string_lossy().into_owned();
    let link_candidate = dir.0.join("valid_cv_for_link");
    fs::create_dir_all(link_candidate.join("bin")).unwrap();
    dir.write_exe(
        &format!("valid_cv_for_link/bin/nextpnr-mistral{}", std::env::consts::EXE_SUFFIX),
        b"bin",
    );
    let link_candidate_str = link_candidate.to_string_lossy().into_owned();
    let dummy_archive = dir.0.join("dummy.tar.gz");
    fs::write(&dummy_archive, b"not-a-tar").unwrap();
    let dummy_archive_str = dummy_archive.to_string_lossy().into_owned();

    // 1. Invalid FPGAFLOW_DB_DIR (relative, '..', symlink, regular file, trailing-separator file,
    //    or child beneath regular file) MUST fail with exact EXIT_REFUSED (2) WITHOUT touching the
    //    default user database dir or any tool pack!
    let file_as_dir = dir.0.join("not_a_directory.txt");
    fs::write(&file_as_dir, b"regular-file").unwrap();
    let file_as_dir_str = file_as_dir.to_string_lossy().into_owned();
    let file_as_dir_trailing = format!("{}/", file_as_dir.display());
    let file_as_dir_child = file_as_dir.join("child").to_string_lossy().into_owned();
    for bad in [
        "relative_db",
        "../escape_db",
        sym_str.as_str(),
        file_as_dir_str.as_str(),
        file_as_dir_trailing.as_str(),
        file_as_dir_child.as_str(),
    ] {
        for args in [
            &["db", "remove", "ice40"][..],
            &["pack", "remove", "ice40"][..],
            &["pack", "remove", "cyclonev", "ice40"][..],
            &["db", "path"][..],
        ] {
            let out = run_with_home(args, &[("FPGAFLOW_DB_DIR", bad)]);
            let txt = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
            assert_eq!(
                out.status.code(),
                Some(EXIT_REFUSED),
                "{args:?} with FPGAFLOW_DB_DIR={bad} must exit EXIT_REFUSED ({EXIT_REFUSED}): {txt}"
            );
            assert!(
                ice_marker.is_file() && ice_np.is_file(),
                "default user iCE40 DB was touched by {args:?} with {bad}!"
            );
            assert!(
                cv_bin.is_file() && cv_marker.is_file(),
                "default user cyclonev pack was touched before upfront DB validation failed on {args:?}!"
            );
        }
    }

    // 2. Invalid FPGAFLOW_PACKS_DIR (relative, '..', symlink, regular file, trailing-separator file,
    //    or child beneath regular file) MUST fail with exact EXIT_REFUSED (2) across remove, dir,
    //    link, unlink, install, and mixed DB+tool remove WITHOUT touching either default user dir!
    for bad in [
        "relative_packs",
        "../escape_packs",
        sym_str.as_str(),
        file_as_dir_str.as_str(),
        file_as_dir_trailing.as_str(),
        file_as_dir_child.as_str(),
    ] {
        for args in [
            &["pack", "remove", "cyclonev"][..],
            &["pack", "remove", "ice40", "cyclonev"][..],
            &["pack", "dir"][..],
            &["pack", "link", "cyclonev", link_candidate_str.as_str()][..],
            &["pack", "unlink", "cyclonev"][..],
            &["pack", "install", "cyclonev"][..],
            &["pack", "install", "ice40", "cyclonev"][..],
            &["pack", "install", "cyclonev", "--file", dummy_archive_str.as_str()][..],
        ] {
            let out = run_with_home(args, &[("FPGAFLOW_PACKS_DIR", bad)]);
            let txt = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
            assert_eq!(
                out.status.code(),
                Some(EXIT_REFUSED),
                "{args:?} with FPGAFLOW_PACKS_DIR={bad} must exit EXIT_REFUSED ({EXIT_REFUSED}): {txt}"
            );
            assert!(
                cv_bin.is_file() && cv_marker.is_file(),
                "default user cyclonev pack was touched by {args:?} with {bad}!"
            );
            assert!(
                ice_marker.is_file() && ice_np.is_file(),
                "default user iCE40 DB was touched before upfront packs validation failed on {args:?}!"
            );
        }
    }

    // 2b. When `packs.json` is an existing directory (not a regular file), upfront preflight MUST
    //     return EXIT_REFUSED (2) BEFORE removing any database or tool pack!
    let dir_reg_path = data_home.join("packs.json");
    fs::create_dir_all(&dir_reg_path).unwrap();
    for args in [
        &["pack", "remove", "cyclonev"][..],
        &["pack", "remove", "ice40", "cyclonev"][..],
        &["pack", "remove", "cyclonev", "ice40"][..],
        &["pack", "link", "cyclonev", link_candidate_str.as_str()][..],
        &["pack", "unlink", "cyclonev"][..],
        &["pack", "install", "cyclonev", "--file", dummy_archive_str.as_str()][..],
    ] {
        let out = run_with_home(args, &[]);
        let txt = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
        assert_eq!(
            out.status.code(),
            Some(EXIT_REFUSED),
            "{args:?} with packs.json as directory must exit EXIT_REFUSED ({EXIT_REFUSED}): {txt}"
        );
        assert!(
            cv_bin.is_file() && cv_marker.is_file(),
            "default user cyclonev pack was touched when packs.json is a directory on {args:?}!"
        );
        assert!(
            ice_marker.is_file() && ice_np.is_file(),
            "default user iCE40 DB was touched before upfront registry validation failed on {args:?}!"
        );
    }
    fs::remove_dir(&dir_reg_path).unwrap();

    // 3. When user home dirs are absent and FPGAFLOW_DB_DIR is unset, `db path` must fail with
    //    EXIT_REFUSED (2) instead of falling back to /tmp / TEMP.
    let out = Command::new(EXE)
        .args(["db", "path"])
        .current_dir(&work_cwd)
        .env_remove("FPGAFLOW_DB_DIR")
        .env_remove("HOME")
        .env_remove("LOCALAPPDATA")
        .env_remove("APPDATA")
        .env_remove("XDG_DATA_HOME")
        .env("TEMP", &temp_root)
        .env("TMP", &temp_root)
        .env("TMPDIR", &temp_root)
        .output()
        .unwrap();
    let txt = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    assert_eq!(
        out.status.code(),
        Some(EXIT_REFUSED),
        "`db path` without home dirs must exit EXIT_REFUSED ({EXIT_REFUSED}) (no /tmp fallback): {txt}"
    );
    assert!(!txt.contains(&*temp_root.to_string_lossy()), "`db path` fell back to TEMP: {txt}");

    #[cfg(windows)]
    let _ = fs::remove_dir(&sym_override);
    #[cfg(unix)]
    let _ = fs::remove_file(&sym_override);
}
