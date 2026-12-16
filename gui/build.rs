// SPDX-License-Identifier: MPL-2.0
use std::env;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    let rc = "assets/brand/studio.rc";
    println!("cargo:rerun-if-changed={rc}");
    println!("cargo:rerun-if-changed=assets/brand/app.ico");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let msvc = env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("msvc");
    let object = out.join(if msvc { "studio.res" } else { "studio.o" });
    let mut cmd = if msvc {
        let mut cmd = Command::new("rc.exe");
        cmd.arg("/nologo").arg("/fo").arg(&object).arg(rc);
        cmd
    } else {
        println!("cargo:rerun-if-env-changed=WINDRES");
        let default = if cfg!(windows) {
            "windres".to_string()
        } else {
            format!("{}-w64-mingw32-windres", env::var("CARGO_CFG_TARGET_ARCH").unwrap())
        };
        let mut cmd = Command::new(env::var("WINDRES").unwrap_or(default));
        cmd.args(["-O", "coff", "-i", rc, "-o"]).arg(&object);
        cmd
    };
    match cmd.status() {
        Ok(status) if status.success() => {
            println!("cargo:rustc-link-arg-bin=fpgaflow-studio={}", object.display());
        }
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => {
            println!("cargo:warning=No Windows resource compiler on PATH. Studio will only have its runtime icon.");
        }
        result => panic!("Could not compile the LogicRook Windows icon: {result:?}"),
    }
}
