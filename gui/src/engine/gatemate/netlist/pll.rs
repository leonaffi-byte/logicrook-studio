// SPDX-License-Identifier: MPL-2.0
//! One characterized CLK0 profile from nextpnr pack_clocking.cc and pll.cc.
//! No dynamic controls, phase taps, feedback or lock/reset behavior.
use serde_json::{json, Value};

// The ideal-clock testbench drives only the configured reference clock
// periodically. Trace the dedicated route from the actual package pin.
pub(super) fn reference(top: &Value, clock: &str) -> Option<()> {
    let port = &top["ports"][clock];
    if port["direction"] != "input" || port["bits"].as_array()?.len() != 1 {
        return None;
    }
    let cells = top["cells"].as_object()?;
    let mut wire = port["bits"][0].as_u64()?;
    for (ty, input, output) in [
        ("CPE_IBUF", "I", "Y"),
        ("IOSEL", "GPIO_IN", "IN1"),
        ("CLKIN", "CLK0", "CLK_REF0"),
        ("PLL", "CLK_REF", "CLK0"),
    ] {
        let c = cells
            .values()
            .find(|c| c["type"] == ty && c["connections"][input][0].as_u64() == Some(wire))?;
        wire = c["connections"][output][0].as_u64()?;
    }
    (cells.values().filter(|c| c["type"] == "PLL").count() == 1).then_some(())
}

pub(super) fn decode(cell: &Value) -> Option<Value> {
    // N1*N2/(2*K*M1*M2) = 10*10/(2*1*2*5) = 5.
    let speed = json!({
        "CLK_OUT_EN":"1","PLL_EN":"1","PLL_RST":"1","LOCK_REQ":"0",
        "CLK270_DOUB":"0","CLK180_DOUB":"0",
        "CFG_A_K":"000000000001","CFG_A_N1":"001010","CFG_A_N2":"0000001010",
        "CFG_A_M1":"000010","CFG_A_M2":"0000000101","CFG_A_PDIV1_SEL":"1",
        "CFG_A_CP_FILTER_CONST":"00100","CFG_A_CI_FILTER_CONST":"00010",
        "CFG_A_PLL_EN_SEL":"0","CFG_A_EN_USR_CFG":"0","CFG_A_EN_COARSE_TUNE":"1",
        "CFG_A_PDIV0_MUX":"1","CFG_A_OP_LOCK":"0","CFG_A_SAR_LIMIT":"010",
        "CFG_A_FAST_LOCK":"1","CFG_A_FILTER_SHIFT":"10","CFG_A_SYNC_BYPASS":"0",
        "CFG_A_LOCK_DETECT_WIN":"0","CFG_A_PFD_SEL":"0","CFG_A_ENFORCE_LOCK":"0",
        "CFG_A_OPEN_LOOP":"0","CFG_A_AO_SW":"01000","CFG_A_COARSE_TUNE":"100",
        "CFG_A_FINE_TUNE":"00011001000"
    });
    let dirs = json!({"CLK_REF":"input","CLK_FEEDBACK":"input","USR_CLK_REF":"input",
        "USR_LOCKED_STDY_RST":"input","CLK0":"output"});
    let mut pins = cell["connections"].clone();
    if cell["parameters"] != speed
        || cell["port_directions"] != dirs
        || pins.as_object()?.len() != 5
        || !cell["attributes"]["NEXTPNR_BEL"]
            .as_str()?
            .ends_with("/PLL0")
    {
        return None;
    }
    for key in ["CLK_REF", "CLK0"] {
        if pins[key].as_array()?.len() != 1 || !pins[key][0].is_u64() {
            return None;
        }
    }
    for key in ["CLK_FEEDBACK", "USR_CLK_REF", "USR_LOCKED_STDY_RST"] {
        if pins[key] != json!([]) {
            return None;
        }
        pins[key] = json!(["0"]);
    }
    Some(
        json!({"type":"CC_PLL","parameters":{"CI_FILTER_CONST":format!("{:032b}",2),
        "CP_FILTER_CONST":format!("{:032b}",4),"LOCK_REQ":"0".repeat(32),
        "OUT_CLK":"50.0","PERF_MD":"SPEED","REF_CLK":"10.0"},
        "connections":pins,"port_directions":dirs,"attributes":{},"hide_name":0}),
    )
}
