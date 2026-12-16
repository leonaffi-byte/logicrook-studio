// SPDX-License-Identifier: MPL-2.0
//! Optional black-box library prepared by scripts/prepare_artix7_library.py.
//! Only use a verified private copy with the original synthesis executable.
use super::*;
use crate::chipdb::{sha256_file, sha256_hex};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(in crate::engine) enum Mode {
    Reference,
    Precompiled,
    OnDemand,
}

fn verified(root: &Path, exe: &Path) -> Option<(Mode, Vec<u8>)> {
    let folder = root.join("xc7-library");
    let record: Value = serde_json::from_slice(&fs::read(folder.join("build.json")).ok()?).ok()?;
    let source = root.join("share/yosys/xilinx/cells_xtra.v");
    if record["format"] != 1
        || record["modules"].as_u64()? == 0
        || record["source"] != sha256_file(&source).ok()?
        || record["synth"] != sha256_file(exe).ok()?
    {
        return None;
    }
    let data = fs::read(folder.join("cells_xtra.il")).ok()?;
    let mode = if record["on_demand"] == true {
        Mode::OnDemand
    } else {
        Mode::Precompiled
    };
    (!data.is_empty() && record["rtlil"] == sha256_hex(&data)).then_some((mode, data))
}

pub(in crate::engine) fn stage(
    tc: &NativeToolchain,
    exe: &Path,
    dir: &Path,
    search: bool,
) -> Result<Mode, Stop> {
    match std::env::var("FPGAFLOW_OPENXC7_LIBRARY").as_deref() {
        Ok("reference") => return Ok(Mode::Reference),
        Ok("auto") | Err(std::env::VarError::NotPresent) => {}
        _ => {
            return Err(Stop::Refused(
                "FPGAFLOW_OPENXC7_LIBRARY must be auto or reference".into(),
            ))
        }
    }
    let Some((mode, bytes)) = verified(&tc.root, exe) else {
        return Ok(Mode::Reference);
    };
    // Older synthesizers use the original begin stage during a mapping search.
    if search && mode == Mode::Precompiled {
        return Ok(Mode::Reference);
    }
    let path = dir.join("xc7_xtra.il");
    use std::io::Write;
    Ok(
        match fs::File::create_new(path).and_then(|mut file| file.write_all(&bytes)) {
            Ok(()) => mode,
            Err(_) => Mode::Reference,
        },
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_changed_executable_library_or_precompiled_data() {
        let base = std::env::temp_dir().join(format!("xc7-declarations-{}", std::process::id()));
        let folder = base.join("xc7-library");
        let src = base.join("share/yosys/xilinx/cells_xtra.v");
        let exe = base.join("synth");
        let il = folder.join("cells_xtra.il");
        fs::create_dir_all(src.parent().unwrap()).unwrap();
        fs::create_dir_all(&folder).unwrap();
        let digest = sha256_hex(b"ok");
        let manifest = serde_json::json!({"format":1,"modules":5,"source":digest,"synth":digest,"rtlil":digest});
        fs::write(folder.join("build.json"), manifest.to_string()).unwrap();
        for path in [&src, &exe, &il] {
            fs::write(path, b"ok").unwrap();
        }
        assert_eq!(
            verified(&base, &exe).unwrap(),
            (Mode::Precompiled, b"ok".to_vec())
        );
        let mut current = manifest;
        current["on_demand"] = Value::Bool(true);
        fs::write(folder.join("build.json"), current.to_string()).unwrap();
        assert_eq!(
            verified(&base, &exe).unwrap(),
            (Mode::OnDemand, b"ok".to_vec())
        );
        for path in [&src, &exe, &il] {
            fs::write(path, b"changed").unwrap();
            assert!(verified(&base, &exe).is_none());
            fs::write(path, b"ok").unwrap();
        }
        fs::remove_file(folder.join("build.json")).unwrap();
        for path in [&src, &exe, &il] {
            fs::remove_file(path).unwrap();
        }
        for path in [
            src.parent().unwrap(),
            &base.join("share/yosys"),
            &base.join("share"),
            &folder,
            &base,
        ] {
            fs::remove_dir(path).unwrap();
        }
    }
}
