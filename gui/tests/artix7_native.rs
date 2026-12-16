// SPDX-License-Identifier: MPL-2.0
//! Build the counter example first, then point FPGAFLOW_XC7_RUN to its output.
use fpgaflow_studio::chip_planner::{load_package, ChipPlanner};
use std::path::PathBuf;

#[test]
#[ignore = "requires OpenXC7 and FPGAFLOW_XC7_RUN pointing to a routed Basys 3 counter"]
fn artix7_package_and_floorplan() {
    let run = PathBuf::from(std::env::var_os("FPGAFLOW_XC7_RUN").unwrap());
    let package = load_package("XC7A35T", "CPG236").unwrap();
    let clk = package.pins.iter().find(|pin| pin.name == "W5").unwrap();
    assert!(clk.bank.is_some());
    assert!(clk.function.contains("MRCC") || clk.function.contains("SRCC"));
    let mut viewer = ChipPlanner::new();
    viewer.load_build(&run, "XC7A35T", "CPG236");
    assert!(viewer.grid_is_device);
    assert!(!viewer.nets.is_empty());
    assert!(viewer.cells.iter().any(|c| c.loc_pin == "W5"));
    assert!(viewer.cells.iter().any(|c| c.loc_pin == "U16"));
    assert_eq!(
        viewer
            .cells
            .iter()
            .filter(|c| c.cell_type == "SLICE_FFX")
            .count(),
        34
    );
    for cell in &viewer.cells {
        assert!(cell.x < viewer.grid_w && cell.y < viewer.grid_h);
    }
}

#[test]
fn reopened_artix7_report_uses_physical_sites_and_no_programmer() {
    let folder = std::env::temp_dir().join(format!("xc7-report-test-{}", std::process::id()));
    std::fs::create_dir(&folder).unwrap();
    let raw = serde_json::json!({
        "part":"xc7a35tcpg236-1", "build":"ok",
        "utilization":[{"name":"LUT_SITES","used":32,"total":20800,"pct":0}],
        "notes":["64 logical LUT entries occupy 32 physical LUT sites."]
    });
    let file = folder.join("flow.json");
    std::fs::write(&file, raw.to_string()).unwrap();
    let result = fpgaflow_studio::core::collect_report(&folder, None, &folder);
    std::fs::remove_file(file).unwrap();
    std::fs::remove_dir(folder).unwrap();
    assert!(result.build_ok);
    assert_eq!(result.utilization[0].used, 32);
    assert_eq!(result.utilization[0].percentage_label(), "<1%");
    assert!(result.notes[0].contains("64 logical"));
    assert!(result.prog_flash.is_empty() && result.prog_sram.is_empty());
}
