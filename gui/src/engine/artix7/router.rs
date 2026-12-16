// SPDX-License-Identifier: MPL-2.0
//! Optional patched nextpnr. Only pair it with a matching OpenXC7 distribution.
use super::*;
use crate::chipdb::sha256_hex;

const NEXT: &str = "7077312a9a78169c8fc43bf104bebcf1c9928e05";

pub(super) struct Router {
    pub exe: PathBuf,
    pub optimized: bool,
    pub extended: bool,
    pub detail: &'static str,
}

fn matches_kit(kit: &serde_json::Value, build: &serde_json::Value, binary: &[u8]) -> bool {
    kit["nextpnr-xilinx-revision"] == NEXT
        && build["nextpnr"] == NEXT
        && !binary.is_empty()
        && build["sha256"].as_str() == Some(sha256_hex(binary).as_str())
}

fn has_extended_parts(kit: &Value, build: &Value) -> bool {
    let patch = include_bytes!("../../../../patches/nextpnr-artix7/0005-artix-shared-dies.patch");
    kit["prjxray-db-revision"] == "76db1a7bd2503f9e25abcb0c06a6d73a472fe5a9"
        && build["patches"]["0005-artix-shared-dies.patch"].as_str()
            == Some(sha256_hex(patch).as_str())
}

fn has_product_timing(build: &Value) -> bool {
    let patch =
        include_bytes!("../../../../patches/nextpnr-artix7/0015-time-registered-products.patch");
    build["patches"]["0015-time-registered-products.patch"].as_str()
        == Some(sha256_hex(patch).as_str())
}

pub(super) fn product_timing(exe: &Path) -> bool {
    exe.parent()
        .and_then(|dir| read_record(dir.join("build.json")))
        .is_some_and(|build| has_product_timing(&build))
}

pub(super) fn has_kintex_bonds(base: &Path) -> bool {
    let patch = include_bytes!("../../../../patches/nextpnr-artix7/0011-kintex-bonds.patch");
    read_record(base.join("xc7-router/build.json")).is_some_and(|build| {
        build["patches"]["0011-kintex-bonds.patch"].as_str() == Some(sha256_hex(patch).as_str())
    })
}

pub(super) fn has_zynq_extension(base: &Path) -> bool {
    let patch = include_bytes!("../../../../patches/nextpnr-artix7/0010-zynq-single-core.patch");
    read_record(base.join("xc7-router/build.json")).is_some_and(|build| {
        build["patches"]["0010-zynq-single-core.patch"].as_str() == Some(sha256_hex(patch).as_str())
    })
}

fn has_fast_placement(build: &Value) -> bool {
    let patch =
        include_bytes!("../../../../patches/nextpnr-artix7/0017-scale-fast-placement.patch");
    build["patches"]["0017-scale-fast-placement.patch"].as_str() == Some(sha256_hex(patch).as_str())
}

pub(super) fn fast_placement(exe: &Path) -> bool {
    exe.parent()
        .and_then(|dir| read_record(dir.join("build.json")))
        .is_some_and(|build| has_fast_placement(&build))
}

/// Verify generated pin and routing data before any design uses it.
pub(super) fn small_database(base: &Path, pins: &Path) -> Result<PathBuf, String> {
    let folder = base.join("xc7-router");
    let chip = folder.join("chipdb-xc7a25t.bin");
    let record = read_record(folder.join("build.json")).unwrap_or_default();
    for file in [chip.as_path(), pins] {
        let name = file.file_name().and_then(|s| s.to_str()).unwrap_or("");
        let hash = record["artix7_fabric"][name].as_str();
        if !fs::read(file)
            .is_ok_and(|data| !data.is_empty() && hash == Some(sha256_hex(&data).as_str()))
        {
            return Err(format!(
                "Missing or invalid Artix-7 package data at {}. Rebuild the LogicRook router.",
                file.display()
            ));
        }
    }
    Ok(chip)
}

pub(super) fn extra_database(
    base: &Path,
    extension: &str,
    die: &str,
    part: &str,
    optimized: bool,
) -> Result<PathBuf, String> {
    let patch = include_bytes!("../../../../patches/nextpnr-artix7/0009-series7-capacity.patch");
    let build = read_record(base.join("xc7-router/build.json")).unwrap_or_default();
    if !optimized
        || build["patches"]["0009-series7-capacity.patch"].as_str()
            != Some(sha256_hex(patch).as_str())
    {
        return Err(format!(
            "{die} needs the updated LogicRook router. Run scripts/build_artix7_router.py and select auto or optimized."
        ));
    }
    let folder = base.join(extension);
    let (option, family) = match extension {
        "xc7-kintex" => (" --kintex-layouts", "kintex7"),
        "xc7-pins" if die == "xc7s100" => (" --extended-pins", "spartan7"),
        "xc7-pins" => (" --extended-pins", "zynq7"),
        _ => ("", ""),
    };
    let record = read_record(folder.join("build.json")).unwrap_or_default();
    let name = format!("chipdb-{die}.bin");
    let chip = folder.join(&name);
    let valid = |key: &str| {
        crate::chipdb::sha256_file(&folder.join(key)).is_ok_and(|hash| record["files"][key] == hash)
    };
    let generator =
        include_bytes!("../../../../patches/nextpnr-artix7/generator-sparse-nodes.patch");
    if record["nextpnr"] != NEXT
        || record["patch"] != sha256_hex(generator)
        || record["xray"] != "8a0a5e656e49d292fd845bceab11401158aa2559"
        || record["meta"] != "6a3545861879366eba686aabf45a447d1fc7dfcf"
        || !valid(&name)
        || (!family.is_empty()
            && (record["combine"] != "234343d23e737e57f2727630e19008b509d7d522"
                || !valid(&format!("{family}/{die}/tilegrid.json"))
                || ["part.yaml", "part.json", "package_pins.csv"]
                    .iter()
                    .any(|file| !valid(&format!("{family}/{part}/{file}")))))
    {
        return Err(format!(
            "Missing or invalid routing data for {die} at {}. Run scripts/build_series7_databases.py{option}.",
            chip.display()
        ));
    }
    Ok(chip)
}

fn read_record(path: PathBuf) -> Option<serde_json::Value> {
    serde_json::from_slice(&fs::read(path).ok()?).ok()
}

fn choose(base: &Path, kit: &Path, mode: &str) -> Result<Router, String> {
    let reference = |detail| Router {
        exe: tool(kit, "nextpnr-xilinx"),
        optimized: false,
        extended: false,
        detail,
    };
    match mode {
        "reference" => return Ok(reference("OpenXC7 reference router")),
        "auto" | "optimized" => {}
        _ => return Err("FPGAFLOW_OPENXC7_ROUTER must be auto, optimized or reference".into()),
    }
    let folder = base.join("xc7-router");
    let exe = folder.join(format!("fpgaflow-xc7{}", std::env::consts::EXE_SUFFIX));
    if exe.is_file() {
        let records = read_record(kit.join("BUILD-INFO.json"))
            .zip(read_record(folder.join("build.json")))
            .filter(|(kit, build)| {
                fs::read(&exe).is_ok_and(|binary| matches_kit(kit, build, &binary))
            });
        if let Some((kit, build)) = records {
            return Ok(Router {
                exe,
                optimized: true,
                extended: has_extended_parts(&kit, &build),
                detail: "LogicRook optimized Artix-7 router",
            });
        }
        if mode == "auto" {
            return Ok(reference(
                "OpenXC7 reference router (optimized build failed its revision or checksum check)",
            ));
        }
    } else if mode == "auto" {
        return Ok(reference("OpenXC7 reference router"));
    }
    Err(format!(
        "No matching optimized router at {}. Run scripts/build_artix7_router.py or set FPGAFLOW_OPENXC7_ROUTER=reference.",
        exe.display()
    ))
}

pub(super) fn select(tc: &NativeToolchain, kit: &Path) -> Result<Router, String> {
    let mode = std::env::var("FPGAFLOW_OPENXC7_ROUTER").unwrap_or_else(|_| "auto".into());
    choose(&tc.root, kit, &mode)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn extension_requires_pinned_device_db_and_router_patch() {
        let patch =
            include_bytes!("../../../../patches/nextpnr-artix7/0005-artix-shared-dies.patch");
        let kit = json!({"prjxray-db-revision": "76db1a7bd2503f9e25abcb0c06a6d73a472fe5a9"});
        let build = json!({"patches": {"0005-artix-shared-dies.patch": sha256_hex(patch)}});
        assert!(has_extended_parts(&kit, &build));
        assert!(!has_extended_parts(&json!({}), &build));
        assert!(!has_extended_parts(&kit, &json!({"patches": {}})));
    }

    #[test]
    fn pairing_requires_the_expected_timing_model() {
        let patch = include_bytes!(
            "../../../../patches/nextpnr-artix7/0015-time-registered-products.patch"
        );
        let key = "0015-time-registered-products.patch";
        let mut build = json!({"patches": {}});
        assert!(!has_product_timing(&build));
        build["patches"][key] = json!(sha256_hex(b"stale"));
        assert!(!has_product_timing(&build));
        build["patches"][key] = json!(sha256_hex(patch));
        assert!(has_product_timing(&build));
    }

    #[test]
    fn fast_placement_needs_the_matching_router_patch() {
        let patch =
            include_bytes!("../../../../patches/nextpnr-artix7/0017-scale-fast-placement.patch");
        let key = "0017-scale-fast-placement.patch";
        let mut build = json!({"patches": {}});
        assert!(!has_fast_placement(&build));
        build["patches"][key] = json!(sha256_hex(b"stale"));
        assert!(!has_fast_placement(&build));
        build["patches"][key] = json!(sha256_hex(patch));
        assert!(has_fast_placement(&build));
    }

    #[test]
    fn router_checks_kit_revision_and_executable() {
        let kit = json!({"nextpnr-xilinx-revision": NEXT});
        let mut build = json!({"nextpnr": NEXT, "sha256": sha256_hex(b"driver")});
        assert!(matches_kit(&kit, &build, b"driver"));
        assert!(!matches_kit(&kit, &build, b"edited"));
        assert!(!matches_kit(&json!({}), &build, b"driver"));
        build["nextpnr"] = json!("other");
        assert!(!matches_kit(&kit, &build, b"driver"));
    }

    #[test]
    fn reference_needs_no_extra_install_and_forced_optimization_fails_closed() {
        let missing = Path::new("missing-test-accelerator");
        for mode in ["auto", "reference"] {
            let result = choose(missing, missing, mode).unwrap();
            assert!(!result.optimized);
            assert_eq!(result.exe, tool(missing, "nextpnr-xilinx"));
        }
        assert!(choose(missing, missing, "optimized").is_err());
        assert!(choose(missing, missing, "optimised").is_err());
    }
}
