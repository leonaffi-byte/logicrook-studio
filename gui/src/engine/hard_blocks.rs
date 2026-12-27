// SPDX-License-Identifier: MPL-2.0
//! Prove the logic around identical hard blocks without expanding the memories
//! or multipliers. Each pair gets independent, arbitrary shared output bits.
//! Every input, including clocks and enables, becomes a SAT proof obligation.
//! Equal configuration, initial contents and input histories imply equal block
//! outputs under the same functional model. This does not validate the IP itself.
use super::*;
use serde_json::json;

fn blocks(m: &Value) -> Option<Vec<String>> {
    let mut names = Vec::new();
    for (name, cell) in m["cells"].as_object()? {
        if matches!(
            cell["type"].as_str()?,
            "DP8KC"
                | "DP16KD"
                | "ECP5_EBR"
                | "PDP16K"
                | "PDPSC16K"
                | "NX_EBR"
                | "MULT18X18D"
                | "DSP48E1"
                | "FPGAFLOW_X7_BRAM"
                | "FPGAFLOW_X7_BRAM_DUAL"
                | "RAM64X1S"
                | "RAM32M"
                | "RAM256X1S"
                | "MULT18X18"
                | "FPGAFLOW_GW_SP9"
                | "ICESTORM_RAM"
                | "SB_MAC16"
        ) {
            names.push(name.clone());
        }
    }
    names.sort();
    Some(names)
}

// Only the unregistered 16x16 product depends exclusively on A and B.
// Configured multipliers use the complete pin mapping below.
fn plain_product(params: &Value) -> bool {
    ["TOPOUTPUT_SELECT", "BOTOUTPUT_SELECT"]
        .iter()
        .all(|&p| params[p] == "11")
        && [
            "MODE_8x8",
            "A_REG",
            "B_REG",
            "TOP_8x8_MULT_REG",
            "BOT_8x8_MULT_REG",
            "PIPELINE_16x16_MULT_REG1",
            "PIPELINE_16x16_MULT_REG2",
        ]
        .iter()
        .all(|&p| params[p] == "0")
}

// The Yosys simulation library has SB_MAC16, but no ICESTORM_DSP wrapper.
// Reconstruct the original buses from nextpnr's numbered pins. Reject any
// connected control or auxiliary port and any missing/ambiguous data bit.
pub(super) fn unpack_product(cell: &Value) -> Option<Value> {
    if cell["type"] != "ICESTORM_DSP" || !plain_product(&cell["parameters"]) {
        return None;
    }
    let mut remaining = cell["connections"].as_object()?.clone();
    let mut out = cell.clone();
    out["type"] = json!("SB_MAC16");
    out["connections"] = json!({});
    out["port_directions"] = json!({});
    for (bus, width, direction) in [("A", 16, "input"), ("B", 16, "input"), ("O", 32, "output")] {
        let mut bits = Vec::new();
        for i in 0..width {
            let key = format!("{bus}_{i}");
            let port = remaining.remove(&key)?;
            let [bit] = port.as_array()?.as_slice() else {
                return None;
            };
            if cell["port_directions"][&key] != direction || bit.as_u64().is_none() {
                return None;
            }
            bits.push(bit.clone());
        }
        out["connections"][bus] = Value::Array(bits);
        out["port_directions"][bus] = json!(direction);
    }
    if remaining
        .values()
        .any(|port| !port.as_array().is_some_and(Vec::is_empty))
    {
        return None;
    }
    Some(out)
}

// A configured multiplier can use every clock, hold, reset and cascade
// pin. Keep these as separate proof obligations, including constant inputs.
const MAC_CONTROLS: &[&str] = &[
    "CLK",
    "CE",
    "AHOLD",
    "BHOLD",
    "CHOLD",
    "DHOLD",
    "IRSTTOP",
    "IRSTBOT",
    "ORSTTOP",
    "ORSTBOT",
    "OLOADTOP",
    "OLOADBOT",
    "ADDSUBTOP",
    "ADDSUBBOT",
    "OHOLDTOP",
    "OHOLDBOT",
    "CI",
    "ACCUMCI",
    "SIGNEXTIN",
];
const MAC_OUTPUTS: &[&str] = &["CO", "ACCUMCO", "SIGNEXTOUT"];

// nextpnr fills in the omitted SB_MAC16 defaults from ice40/cells.cc.
// Normalize only documented parameters and never mask unknown values.
fn mac_parameters(params: &Value) -> Option<Value> {
    let mut rest = params.as_object()?.clone();
    let mut values = json!({});
    for key in [
        "NEG_TRIGGER",
        "C_REG",
        "A_REG",
        "B_REG",
        "D_REG",
        "TOP_8x8_MULT_REG",
        "BOT_8x8_MULT_REG",
        "PIPELINE_16x16_MULT_REG1",
        "PIPELINE_16x16_MULT_REG2",
        "TOPADDSUB_UPPERINPUT",
        "BOTADDSUB_UPPERINPUT",
        "MODE_8x8",
        "A_SIGNED",
        "B_SIGNED",
        "TOPOUTPUT_SELECT",
        "TOPADDSUB_LOWERINPUT",
        "TOPADDSUB_CARRYSELECT",
        "BOTOUTPUT_SELECT",
        "BOTADDSUB_LOWERINPUT",
        "BOTADDSUB_CARRYSELECT",
    ] {
        let default = if key.ends_with("SELECT") || key.ends_with("LOWERINPUT") {
            "00"
        } else {
            "0"
        };
        let value = rest.remove(key).unwrap_or_else(|| json!(default));
        let bits = value.as_str()?;
        if bits.len() != default.len() || !bits.bytes().all(|b| matches!(b, b'0' | b'1')) {
            return None;
        }
        values[key] = value;
    }
    rest.is_empty().then_some(values)
}

pub(super) fn unpack_mac(cell: &Value) -> Option<Value> {
    if cell["type"] != "ICESTORM_DSP" || cell["parameters"].as_object()?.len() != 20 {
        return None;
    }
    mac_parameters(&cell["parameters"])?;
    let mut out = cell.clone();
    out["type"] = json!("SB_MAC16");
    out["connections"] = json!({});
    out["port_directions"] = json!({});
    let mut pins = cell["connections"].as_object()?.clone();
    let mut directions = cell["port_directions"].as_object()?.clone();
    for pin in ["A", "B", "C", "D", "O"]
        .into_iter()
        .chain(MAC_CONTROLS.iter().copied())
        .chain(MAC_OUTPUTS.iter().copied())
    {
        let width = match pin {
            "A" | "B" | "C" | "D" => 16,
            "O" => 32,
            _ => 1,
        };
        let aux = MAC_OUTPUTS.contains(&pin);
        let dir = if aux || pin == "O" { "output" } else { "input" };
        let mut bits = Vec::new();
        for i in 0..width {
            let key = if width == 1 {
                pin.to_owned()
            } else {
                format!("{pin}_{i}")
            };
            if directions.remove(&key)? != dir {
                return None;
            }
            match pins.remove(&key)?.as_array()?.as_slice() {
                [v] if v.as_u64().is_some() => bits.push(v.clone()),
                [] if aux => (),
                // nextpnr ice40/pack.cc disconnects high CE and other
                // constant-low data/control inputs. It never drops CLK.
                [] if dir == "input" && pin != "CLK" => {
                    bits.push(json!(if pin == "CE" { "1" } else { "0" }))
                }
                _ => return None,
            }
        }
        if !bits.is_empty() {
            out["connections"][pin] = Value::Array(bits);
            out["port_directions"][pin] = json!(dir);
        }
    }
    (pins.is_empty() && directions.is_empty()).then_some(out)
}

fn match_product_names(module: &mut Value) -> Option<()> {
    let cells = module["cells"].as_object_mut()?;
    let names: Vec<_> = cells
        .iter()
        .filter(|(_, cell)| cell["type"] == "SB_MAC16")
        .map(|(name, _)| name.clone())
        .collect();
    for name in names {
        let mut cell = cells.remove(&name)?;
        let pins = cell["connections"].as_object()?;
        if pins.len() == 3 {
            if !plain_product(&cell["parameters"])
                || !["A", "B", "O"].iter().all(|&p| pins.contains_key(p))
            {
                return None;
            }
        } else {
            if !["A", "B", "C", "D", "O"]
                .iter()
                .chain(MAC_CONTROLS)
                .all(|&p| pins.contains_key(p))
            {
                return None;
            }
            cell["parameters"] = mac_parameters(&cell["parameters"])?;
        }
        if cells.insert(format!("{name}_DSP"), cell).is_some() {
            return None;
        }
    }
    Some(())
}

// nextpnr ice40/pack.cc packs SB_RAM40_4K into scalar pins and two
// clock polarity bits. Only translate the synthesis copy for the SAT
// obligations. Simulation still runs the independent Yosys RAM model.
fn pack_ice40_rams(module: &mut Value) -> Option<()> {
    let cells = module["cells"].as_object_mut()?;
    if cells.values().any(|c| c["type"] == "ICESTORM_RAM") {
        return None;
    }
    let names: Vec<_> = cells
        .iter()
        .filter(|(_, c)| {
            c["type"]
                .as_str()
                .is_some_and(|t| t.starts_with("SB_RAM40_4K"))
        })
        .map(|(name, _)| name.clone())
        .collect();
    for name in names {
        let cell = cells.remove(&name)?;
        let (neg_r, neg_w) = match cell["type"].as_str()? {
            "SB_RAM40_4K" => (false, false),
            "SB_RAM40_4KNR" => (true, false),
            "SB_RAM40_4KNW" => (false, true),
            "SB_RAM40_4KNRNW" => (true, true),
            _ => return None,
        };
        let mut params = cell["parameters"].clone();
        // External initialization files can differ even with equal file names.
        if params.as_object()?.keys().any(|k| {
            !matches!(k.as_str(), "READ_MODE" | "WRITE_MODE")
                && !k
                    .strip_prefix("INIT_")
                    .is_some_and(|s| s.len() == 1 && s.as_bytes()[0].is_ascii_hexdigit())
        }) {
            return None;
        }
        params["NEG_CLK_R"] = json!(if neg_r { "1" } else { "0" });
        params["NEG_CLK_W"] = json!(if neg_w { "1" } else { "0" });
        let mut packed = json!({"type":"ICESTORM_RAM", "parameters":params,
            "connections":{}, "port_directions":{}});
        let pins = cell["connections"].as_object()?;
        if pins.len() != 11 {
            return None;
        }
        for (pin, bits) in pins {
            let (base, width) = match pin.as_str() {
                "RCLKN" if neg_r => ("RCLK", 1),
                "WCLKN" if neg_w => ("WCLK", 1),
                "RCLK" if !neg_r => ("RCLK", 1),
                "WCLK" if !neg_w => ("WCLK", 1),
                "RE" | "WE" | "RCLKE" | "WCLKE" => (pin.as_str(), 1),
                "RADDR" | "WADDR" => (pin.as_str(), 11),
                "MASK" | "WDATA" | "RDATA" => (pin.as_str(), 16),
                _ => return None,
            };
            let direction = if base == "RDATA" { "output" } else { "input" };
            let bits = bits.as_array()?;
            if bits.len() != width || cell["port_directions"][pin] != direction {
                return None;
            }
            for (i, bit) in bits.iter().enumerate() {
                let key = if width == 1 {
                    base.to_owned()
                } else {
                    format!("{base}_{i}")
                };
                packed["connections"][&key] = json!([bit]);
                packed["port_directions"][&key] = json!(direction);
            }
        }
        if cells.insert(format!("{name}_RAM"), packed).is_some() {
            return None;
        }
    }
    Some(())
}

// Precompute every net ID consumed by any module port or non-output cell pin in O(C),
// replacing repeated O(B * P * C) scans in `hard_blocks::pair`.
fn used_nets(m: &Value) -> Option<HashSet<u64>> {
    let mut used = HashSet::new();
    for port in m["ports"].as_object()?.values() {
        for bit in port["bits"].as_array()? {
            if let Some(id) = bit.as_u64() {
                used.insert(id);
            }
        }
    }
    for cell in m["cells"].as_object()?.values() {
        for (name, bits) in cell["connections"].as_object()? {
            if cell["port_directions"][name] != "output" {
                for bit in bits.as_array()? {
                    if let Some(id) = bit.as_u64() {
                        used.insert(id);
                    }
                }
            }
        }
    }
    Some(used)
}

fn mark_used(used: &mut HashSet<u64>, bits: &Value) {
    if let Some(arr) = bits.as_array() {
        for bit in arr {
            if let Some(id) = bit.as_u64() {
                used.insert(id);
            }
        }
    }
}

// In 9-bit mode bit 8 cannot affect the other eight lanes. Permit an
// unspecified parity data pin only when neither parity output has any fanout.
fn unused_parity(used: &HashSet<u64>, block: &Value) -> Option<bool> {
    unused_lane(used, block, "8")
}

fn unused_lane(used: &HashSet<u64>, block: &Value, bit: &str) -> Option<bool> {
    Some(unused_output(used, block, &format!("DOA{bit}"))? && unused_output(used, block, &format!("DOB{bit}"))?)
}

fn unused_output(used: &HashSet<u64>, block: &Value, pin: &str) -> Option<bool> {
    let bits = block["connections"][pin].as_array()?;
    if bits.is_empty() {
        return None;
    }
    for wire in bits {
        let bit = wire.as_u64()?;
        if used.contains(&bit) {
            return Some(false);
        }
    }
    Some(true)
}

fn normalize_multiplier(cell: &mut Value) -> Option<()> {
    // The unregistered multiplier may have explicit constant C muxes in
    // place of constant wires. Leave any other configuration to induction.
    for i in 0..18 {
        let pin = format!("C{i}");
        if let Some(sel) = cell["parameters"]
            .as_object_mut()?
            .remove(&format!("{pin}MUX"))
        {
            let value = sel.as_str()?.trim_end();
            if !matches!(value, "0" | "1") || cell["connections"][&pin] != json!([]) {
                return None;
            }
            cell["connections"][pin] = json!([value]);
        }
    }
    if !cell["parameters"].as_object()?.is_empty() {
        return None;
    }
    // nextpnr lists optional open inputs which Yosys omits entirely.
    let mut optional = Vec::new();
    for (pin, bits) in cell["connections"].as_object()? {
        if bits.as_array()?.is_empty() && cell["port_directions"][pin] == "input" {
            optional.push(pin.clone());
        }
    }
    for pin in optional {
        cell["connections"].as_object_mut()?.remove(&pin);
        cell["port_directions"].as_object_mut()?.remove(&pin);
    }
    Some(())
}

pub(super) fn expose(m: &mut Value, name: &str, direction: &str, bits: &Value) -> Option<()> {
    if m["ports"].get(name).is_some() || m["netnames"].get(name).is_some() {
        return None;
    }
    m["ports"][name] = json!({"direction": direction, "bits": bits});
    m["netnames"][name] = json!({"hide_name": 0, "bits": bits, "attributes": {}});
    Some(())
}

// Accept only the symmetric DP8KC modes we model. The x18 pseudo-dual
// port uses *both* DI buses for writes, even with WEB tied low.
fn ram_width(params: &Value) -> Option<u32> {
    let bits = params["DATA_WIDTH_A"].as_str()?;
    if bits.len() != 32 || params["DATA_WIDTH_B"] != bits {
        return None;
    }
    let width = u32::from_str_radix(bits, 2).ok()?;
    matches!(width, 1 | 2 | 4 | 9 | 18).then_some(width)
}

// Only called for unspecified data/address bits left open by the packer.
// The enables themselves remain proof obligations.
fn unused_ram_input(pin: &str, width: u32, cell: &Value) -> bool {
    let pins = &cell["connections"];
    if pin.starts_with("ADB") {
        return pins["CEB"] == json!(["0"]);
    }
    if pin.starts_with("DIB") {
        return width != 18 && pins["WEB"] == json!(["0"]);
    }
    let Some(lane) = pin.strip_prefix("DIA").and_then(|s| s.parse::<u32>().ok()) else {
        return false;
    };
    lane <= 8
        && match width {
            1 => lane != 1,
            2 => !matches!(lane, 2 | 5),
            4 => lane >= 4,
            _ => false,
        }
}

// An unused ECP5 clock can be packed as a high tie followed by INV.
// Compare the effective constant at the clock pin. An active clock or
// an unsupported mux still requires an identical polarity on both sides.
fn normalize_tied_clocks(cell: &mut Value) {
    for (pin, mux) in [("CLKA", "CLKAMUX"), ("CLKB", "CLKBMUX")] {
        if cell["parameters"][mux] != "INV" {
            continue;
        }
        let bits = &mut cell["connections"][pin];
        if *bits == json!(["1"]) {
            *bits = json!(["0"]);
        } else if *bits == json!(["0"]) {
            *bits = json!(["1"]);
        } else {
            continue;
        }
        cell["parameters"][mux] = json!(pin);
    }
}

// The XC7 packer ties unconnected register controls to zero. A missing
// input is equivalent to that tie only when its register is bypassed.
// Never discard an active reset, enable or clock to make a pair match.
fn complete_xc7_product(cell: &mut Value) -> Option<()> {
    let params = &cell["parameters"];
    if params["USE_DPORT"] != "FALSE"
        || params["USE_MULT"] != "MULTIPLY"
        || params["USE_SIMD"] != "ONE48"
        || params["A_INPUT"] != "DIRECT"
        || params["B_INPUT"] != "DIRECT"
    {
        return None;
    }
    let depth = |k: &str| u32::from_str_radix(params[k].as_str()?, 2).ok();
    let mut unused = Vec::new();
    for (pin, control) in [
        ("CEA1", "AREG"),
        ("CEA2", "AREG"),
        ("RSTA", "AREG"),
        ("CEB1", "BREG"),
        ("CEB2", "BREG"),
        ("RSTB", "BREG"),
        ("CEM", "MREG"),
        ("RSTM", "MREG"),
        ("CEC", "CREG"),
        ("RSTC", "CREG"),
        ("CED", "DREG"),
        ("CEAD", "ADREG"),
        ("RSTD", "DREG"),
        ("CEP", "PREG"),
        ("RSTP", "PREG"),
        ("CEALUMODE", "ALUMODEREG"),
        ("RSTALUMODE", "ALUMODEREG"),
        ("CEINMODE", "INMODEREG"),
        ("RSTINMODE", "INMODEREG"),
        ("CECTRL", "OPMODEREG"),
        ("RSTCTRL", "OPMODEREG"),
        ("CECARRYIN", "CARRYINREG"),
        ("RSTALLCARRYIN", "CARRYINREG"),
    ] {
        if cell["connections"].get(pin).is_some() {
            continue;
        }
        let n = depth(control)?;
        if n != 0 && !(matches!(pin, "CEA1" | "CEB1") && n == 1) {
            return None;
        }
        if matches!(pin, "CECTRL" | "RSTCTRL") && depth("CARRYINSELREG")? != 0 {
            return None;
        }
        if pin == "RSTD" && depth("ADREG")? != 0 {
            return None;
        }
        if pin == "RSTALLCARRYIN" && depth("CARRYINSELREG")? != 0 {
            return None;
        }
        unused.push(pin);
    }
    for pin in unused {
        cell["connections"][pin] = json!(["0"]);
        cell["port_directions"][pin] = json!("input");
    }
    for pin in [
        "A",
        "B",
        "C",
        "D",
        "ACIN",
        "BCIN",
        "PCIN",
        "CLK",
        "P",
        "INMODE",
        "OPMODE",
        "ALUMODE",
        "CARRYIN",
        "CARRYINSEL",
    ] {
        cell["connections"].get(pin)?;
    }
    Some(())
}

pub(super) fn pair(gold: &mut Value, gate: &mut Value) -> Option<usize> {
    let names = blocks(gold)?;
    if names.is_empty() || names != blocks(gate)? {
        return None;
    }
    let mut gold_used = used_nets(gold)?;
    let mut gate_used = used_nets(gate)?;
    for (i, name) in names.iter().enumerate() {
        let mut a = gold["cells"][name].clone();
        let mut b = gate["cells"][name].clone();
        // Only a validated synthesis primitive can establish a RAM pair.
        if a["type"] == "ECP5_EBR" || a["type"] == "NX_EBR" {
            return None;
        }
        if a["type"] == "DP16KD" {
            a = ecp5_ram::convert(&a, false)?.0;
        } else if a["type"] == "PDPSC16K" || a["type"] == "PDP16K" {
            a = nexus_ram::source(&a)?;
        }
        if a["type"] != b["type"] {
            return None;
        }
        if a["type"] == "MULT18X18" && !(nexus_dsp::complete(&a) && nexus_dsp::complete(&b)) {
            return None;
        }
        if a["type"] == "ECP5_EBR" {
            normalize_tied_clocks(&mut a);
            normalize_tied_clocks(&mut b);
        }
        if a["type"] == "DSP48E1" {
            if b["type"] != "DSP48E1" {
                return None;
            }
            complete_xc7_product(&mut a)?;
            complete_xc7_product(&mut b)?;
        }
        let width = if a["type"] == "DP8KC" {
            let params = &a["parameters"];
            if params != &b["parameters"] || params.as_object()?.keys().any(|k| k.ends_with("MUX"))
            {
                return None;
            }
            ram_width(params)?
        } else if a["type"] == "FPGAFLOW_GW_SP9"
            || a["type"] == "ICESTORM_RAM"
            || a["type"] == "SB_MAC16"
            || a["type"] == "ECP5_EBR"
            || a["type"] == "NX_EBR"
            || a["type"] == "MULT18X18"
            || a["type"] == "DSP48E1"
            || a["type"] == "FPGAFLOW_X7_BRAM"
            || a["type"] == "FPGAFLOW_X7_BRAM_DUAL"
            || a["type"] == "RAM64X1S"
            || a["type"] == "RAM32M"
            || a["type"] == "RAM256X1S"
        {
            if a["parameters"] != b["parameters"] {
                return None;
            }
            0
        } else if a["type"] == "MULT18X18D" {
            normalize_multiplier(&mut a)?;
            normalize_multiplier(&mut b)?;
            0
        } else {
            return None;
        };
        if a["port_directions"] != b["port_directions"]
            || a["connections"].as_object()?.len() != b["connections"].as_object()?.len()
        {
            return None;
        }
        // A single-port memory can have an unused port B of another width.
        // Only accept its unspecified address/data lanes when both
        // implementations have a permanently inactive port. Keep all
        // controls and the effective clock as proof obligations.
        let inactive_b = a["type"] == "ECP5_EBR"
            && ["CEB", "WEB", "CLKB"].iter().all(|&key| {
                a["connections"][key] == json!(["0"]) && b["connections"][key] == json!(["0"])
            });
        let (wa, wb) = (&a["parameters"]["DATA_WIDTH_A"], &a["parameters"]["DATA_WIDTH_B"]);
        let same_lanes = a["parameters"]["MODE"] != "PDPW16KD" && (wa == wb || (wa == "9" && wb == "18" && inactive_b));
        for (pin, lhs) in a["connections"].as_object()? {
            let rhs = &b["connections"][pin];
            let direction = match a["port_directions"][pin].as_str()? {
                "input" => "output",
                "output" => "input",
                _ => return None,
            };
            // Equally wide ports store and return a data bit on the same lane, so it may be
            // unspecified if no output uses it. B cannot sample its data with WEB low, and
            // neither data nor address when it is switched off, whatever its width.
            if a["type"] == "ECP5_EBR"
                && (same_lanes || (inactive_b && a["parameters"]["MODE"] != "PDPW16KD" && !pin.starts_with("DIA")))
                && direction == "output"
                && lhs == &json!(["x"])
                && rhs == &json!(["0"])
                && ((pin.starts_with("DIB")
                    && a["connections"]["WEB"] == json!(["0"])
                    && b["connections"]["WEB"] == json!(["0"]))
                    || (pin.starts_with("ADB") && inactive_b)
                    || (pin.starts_with("DIA")
                        && unused_lane(&gold_used, &a, &pin[3..])?
                        && unused_lane(&gate_used, &b, &pin[3..])?))
            {
                continue;
            }
            // Two 36-bit ports return each data bit on the output of the same name.
            if a["parameters"]["MODE"] == "PDPW16KD"
                && pin.starts_with("DI")
                && lhs == &json!(["x"])
                && rhs == &json!(["0"])
            {
                let output = pin.replace("DI", "DO");
                if unused_output(&gold_used, &a, &output)? && unused_output(&gate_used, &b, &output)? {
                    continue;
                }
            }
            if width != 0 && direction == "output" && lhs == &json!(["x"]) && rhs == &json!([]) {
                if unused_ram_input(pin, width, &a)
                    || (width == 9
                        && pin == "DIA8"
                        && unused_parity(&gold_used, &a)?
                        && unused_parity(&gate_used, &b)?)
                {
                    continue;
                }
            }
            let lanes = if a["type"] == "SB_MAC16" {
                match (pin.as_str(), direction) {
                    ("A" | "B" | "C" | "D", "output") => 16,
                    ("O", "input") => 32,
                    (key, "output") if MAC_CONTROLS.contains(&key) => 1,
                    (key, "input") if MAC_OUTPUTS.contains(&key) => 1,
                    _ => return None,
                }
            } else if a["type"] == "FPGAFLOW_GW_SP9" {
                match (pin.as_str(), direction) {
                    ("DI", "output") => 36,
                    ("AD", "output") => 14,
                    ("BLKSEL", "output") => 3,
                    ("CLK" | "CE" | "WRE" | "RESET" | "OCE", "output") => 1,
                    ("DO", "input") => 9,
                    _ => return None,
                }
            } else if a["type"] == "RAM32M" {
                match (pin.as_str(), direction) {
                    ("ADDRA" | "ADDRB" | "ADDRC" | "ADDRD", "output") => 5,
                    ("DIA" | "DIB" | "DIC", "output") => {
                        if lhs == &json!(["x", "x"]) && lhs == rhs {
                            // Only padding lanes may have unconnected data.
                            // The corresponding read wires must have no consumers.
                            let output = pin.replace("DI", "DO");
                            if !unused_output(&gold_used, &a, &output)?
                                || !unused_output(&gate_used, &b, &output)?
                            {
                                return None;
                            }
                            continue;
                        }
                        2
                    }
                    ("DOA" | "DOB" | "DOC", "input") => 2,
                    ("WCLK" | "WE", "output") => 1,
                    _ => return None,
                }
            } else if a["type"] == "RAM256X1S" {
                match (pin.as_str(), direction) {
                    ("A", "output") => 8,
                    ("D" | "WCLK" | "WE", "output") | ("O", "input") => 1,
                    _ => return None,
                }
            } else if a["type"] == "FPGAFLOW_X7_BRAM" || a["type"] == "FPGAFLOW_X7_BRAM_DUAL" {
                let dual = a["type"] == "FPGAFLOW_X7_BRAM_DUAL";
                let halves = usize::from_str_radix(a["parameters"]["HALVES"].as_str()?, 2).ok()?;
                if !matches!(halves, 1 | 2) {
                    return None;
                }
                match (pin.as_str(), direction) {
                    ("CLKBWRCLK" | "ENBWREN", "output") if dual => 1,
                    ("DIBDI", "output") if dual => 16 * halves,
                    ("DIPBDIP", "output") if dual => 2 * halves,
                    ("WEBWE", "output") if dual => 4 * halves,
                    ("ADDRBWRADDR", "output") if dual => {
                        if halves == 2 {
                            16
                        } else {
                            14
                        }
                    }
                    ("ADDRARDADDR", "output") => {
                        if halves == 2 {
                            16
                        } else {
                            14
                        }
                    }
                    ("DIADI", "output") | ("DOADO" | "DOBDO", "input") => 16 * halves,
                    ("DIPADIP" | "WEA", "output") | ("DOPADOP" | "DOPBDOP", "input") => 2 * halves,
                    ("CLKARDCLK" | "ENARDEN", "output") => 1,
                    _ => return None,
                }
            } else if a["type"] == "DSP48E1" {
                match (pin.as_str(), direction) {
                    // Keep both ends of a cascade in the proof. The producer
                    // drives an arbitrary shared PCOUT and every bit feeding
                    // the consuming PCIN must match, including its order.
                    ("P" | "PCOUT", "input") => 48,
                    ("ACOUT", "input") => 30,
                    ("BCOUT", "input") => 18,
                    ("CARRYOUT", "input") => 4,
                    (
                        "CARRYCASCOUT" | "MULTSIGNOUT" | "OVERFLOW" | "UNDERFLOW" | "PATTERNDETECT"
                        | "PATTERNBDETECT",
                        "input",
                    ) => 1,
                    ("A" | "ACIN", "output") => 30,
                    ("B" | "BCIN", "output") => 18,
                    ("C" | "PCIN", "output") => 48,
                    ("D", "output") => 25,
                    ("OPMODE", "output") => 7,
                    ("INMODE", "output") => 5,
                    ("ALUMODE", "output") => 4,
                    ("CARRYINSEL", "output") => 3,
                    ("CARRYIN" | "CARRYCASCIN" | "MULTSIGNIN" | "CLK", "output") => 1,
                    (k, "output") if k.starts_with("RST") || k.starts_with("CE") => 1,
                    _ => return None,
                }
            } else if a["type"] == "NX_EBR" {
                nexus_ram::width(pin)?
            } else if a["type"] == "MULT18X18" {
                nexus_dsp::width(pin)?
            } else {
                1
            };
            for bits in [lhs, rhs] {
                let bits = bits.as_array()?;
                if bits.len() != lanes
                    || bits.iter().any(|bit| {
                        bit.as_u64().is_none()
                            && (direction == "input" || (bit != "0" && bit != "1"))
                    })
                {
                    return None;
                }
            }
            let port = format!("__fpga_block_{i}_{pin}");
            expose(gold, &port, direction, lhs)?;
            expose(gate, &port, direction, rhs)?;
            mark_used(&mut gold_used, lhs);
            mark_used(&mut gate_used, rhs);
        }
        gold["cells"].as_object_mut()?.remove(name)?;
        gate["cells"].as_object_mut()?.remove(name)?;
    }
    Some(names.len())
}

/// Whether the netlist has memory cells.
pub(super) fn has_memory(post: &str) -> bool {
    [
        "TRELLIS_RAMW", r#""MODE":"DPRAM""#, "ICESTORM_RAM", "DP8KC", "FPGAFLOW_X7_BRAM", "FPGAFLOW_GW_SP9",
        "RAM64X1S", "RAM32M", "RAM256X1S", "ECP5_EBR", "NX_EBR", "OXIDE_EBR", "DP16KD",
        "MISTRAL_M10K", "MISTRAL_MLAB", "CC_BRAM_20K", "CC_BRAM_40K",
    ]
    .iter()
    .any(|cell| post.contains(cell))
}

pub(super) fn prepare(dir: &Path, top: &str, post: &str, lib: &str) -> Option<(usize, usize)> {
    // A packed memory left in the check netlist failed validation.
    if post.contains(r#""type":"OXIDE_EBR""#) {
        return None;
    }
    let distributed = post.contains("TRELLIS_RAMW") || post.contains(r#""MODE":"DPRAM""#);
    let ice_ram = post.contains("ICESTORM_RAM");
    let ice_product = post.contains("SB_MAC16");
    if !distributed
        && !ice_ram
        && !ice_product
        && !post.contains("DP8KC")
        && !post.contains("MULT18X18D")
        && !post.contains("DSP48E1")
        && !post.contains("FPGAFLOW_X7_BRAM")
        && !post.contains(r#""type":"FPGAFLOW_GW_SP9""#)
        && !post.contains("RAM64X1S")
        && !post.contains("RAM32M")
        && !post.contains("RAM256X1S")
        && !post.contains(r#""type":"MULT18X18""#)
        && !post.contains("ECP5_EBR")
        && !post.contains("NX_EBR")
        && !post.contains("DP16KD")
    {
        return Some((0, 0));
    }
    let mut gold: Value =
        serde_json::from_slice(&fs::read(dir.join("synth_formal.json")).ok()?).ok()?;
    let mut gate: Value = serde_json::from_str(post).ok()?;
    let modules = gate["modules"].as_object_mut()?;
    if modules.len() != 1 {
        return None;
    }
    if ice_ram {
        pack_ice40_rams(&mut gold["modules"][top])?;
    }
    if ice_product {
        match_product_names(&mut gold["modules"][top])?;
    }
    let original = &mut gold["modules"][top];
    let routed = modules.values_mut().next()?;
    if post.contains("RAM64X1S") {
        let cells = routed["cells"].as_object_mut()?;
        let names: Vec<_> = cells
            .iter()
            .filter(|(_, c)| c["type"] == "RAM64X1S")
            .map(|(name, _)| name.clone())
            .collect();
        for name in names {
            let mut cell = cells.remove(&name)?;
            let logical = name.strip_suffix("/ADDR").unwrap_or(&name);
            if original["cells"][logical]["parameters"]
                .get("IS_WCLK_INVERTED")
                .is_none()
                && cell["parameters"]["IS_WCLK_INVERTED"]
                    .as_str()?
                    .bytes()
                    .all(|b| b == b'0')
            {
                cell["parameters"]
                    .as_object_mut()?
                    .remove("IS_WCLK_INVERTED");
            }
            if cells.insert(logical.to_owned(), cell).is_some() {
                return None;
            }
        }
    }
    let memories = if distributed {
        let machxo = if lib.contains("-DFPGAFLOW_MACHXO") {
            true
        } else if lib.contains("+/ecp5/cells_sim.v") {
            false
        } else {
            return None;
        };
        distributed_ram::pair(original, routed, machxo)?
    } else {
        0
    };
    let count = if memories > 0 && blocks(original)?.is_empty() && blocks(routed)?.is_empty() {
        0
    } else {
        pair(original, routed)?
    };
    for (name, data) in [
        ("transition_gold.json", gold),
        ("transition_gate.json", gate),
    ] {
        fs::write(dir.join(name), serde_json::to_vec(&data).ok()?).ok()?;
    }
    Some((count, memories))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ecp5_block_pair_checks_contents_and_exposes_control_pins() {
        let cell = ecp5_ram::fixture();
        let gate = ecp5_ram::convert(&cell, true).unwrap().0;
        let module = |c: &Value| json!({"ports":{}, "netnames":{}, "cells":{"mem":c}});
        let mut a = module(&cell);
        let mut b = module(&gate);
        b["cells"]["mem"]["connections"]["WEA"] = json!(["0"]);
        assert_eq!(pair(&mut a, &mut b), Some(1));
        assert_eq!(a["ports"].as_object().unwrap().len(), 116);
        let we = "__fpga_block_0_WEA";
        assert_eq!(a["ports"][we]["direction"], "output");
        assert_ne!(a["ports"][we]["bits"], b["ports"][we]["bits"]);
        assert_eq!(a["ports"]["__fpga_block_0_DOB7"]["direction"], "input");
        for (pin, changed) in [
            ("/parameters/INIT_DATA", json!("0".repeat(18432))),
            ("/parameters/CLKAMUX", json!("INV")),
            ("/connections/DIA0", json!(["x"])),
            ("/connections/WEA", json!([])),
        ] {
            let mut bad = gate.clone();
            *bad.pointer_mut(pin).unwrap() = changed;
            assert_eq!(pair(&mut module(&cell), &mut module(&bad)), None);
        }
        assert_eq!(pair(&mut module(&gate), &mut module(&gate)), None);
    }

    #[test]
    fn unused_bits_of_equally_wide_ecp5_ports_need_no_data() {
        let module = |c: &Value| json!({"ports":{}, "netnames":{}, "cells":{"mem":c}});
        for (width, bit) in [(2, 1), (4, 3), (9, 5), (18, 17)] {
            let mut cell = ecp5_ram::fixture();
            for port in ["A", "B"] {
                cell["parameters"][format!("DATA_WIDTH_{port}")] = json!(format!("{width:032b}"));
            }
            cell["connections"]["WEB"] = json!(["0"]);
            let (written, idle) = (format!("DIA{bit}"), format!("DIB{bit}"));
            cell["connections"][&written] = json!(["x"]);
            cell["connections"][&idle] = json!(["x"]);
            let mut gate = ecp5_ram::convert(&cell, true).unwrap().0;
            gate["connections"][&written] = json!(["0"]);
            gate["connections"][&idle] = json!(["0"]);
            assert_eq!(pair(&mut module(&cell), &mut module(&gate)), Some(1), "{width}");
            for output in [format!("DOA{bit}"), format!("DOB{bit}")] {
                let reader = json!({"type":"$not", "port_directions":{"A":"input"},
                    "connections":{"A":cell["connections"][&output]}});
                let (mut a, mut b) = (module(&cell), module(&gate));
                b["cells"]["reader"] = reader;
                assert_eq!(pair(&mut a, &mut b), None, "{width} {output}");
            }
            // Port B may write, or the ports may number their bits differently.
            let mut bad = (cell.clone(), gate.clone());
            for side in [&mut bad.0, &mut bad.1] {
                side["connections"]["WEB"] = json!([5]);
            }
            assert_eq!(pair(&mut module(&bad.0), &mut module(&bad.1)), None, "{width}");
            let mut uneven = cell.clone();
            uneven["parameters"]["DATA_WIDTH_B"] = json!(format!("{:032b}", 1));
            let mut gate = ecp5_ram::convert(&uneven, true).unwrap().0;
            gate["connections"][&written] = json!(["0"]);
            gate["connections"][&idle] = json!(["0"]);
            assert_eq!(pair(&mut module(&uneven), &mut module(&gate)), None, "{width}");
        }
    }

    #[test]
    fn a_switched_off_ecp5_port_needs_no_data_at_any_width() {
        let module = |c: &Value| json!({"ports":{}, "netnames":{}, "cells":{"mem":c}});
        for width in [1, 2, 4, 9, 18] {
            let mut cell = ecp5_ram::fixture();
            cell["parameters"]["DATA_WIDTH_A"] = json!(format!("{width:032b}"));
            cell["parameters"]["DATA_WIDTH_B"] = json!(format!("{:032b}", 18));
            for pin in ["CEB", "WEB", "CLKB"] {
                cell["connections"][pin] = json!(["0"]);
            }
            cell["connections"]["DIB3"] = json!(["x"]);
            cell["connections"]["ADB5"] = json!(["x"]);
            let mut gate = ecp5_ram::convert(&cell, true).unwrap().0;
            gate["connections"]["DIB3"] = json!(["0"]);
            gate["connections"]["ADB5"] = json!(["0"]);
            assert_eq!(pair(&mut module(&cell), &mut module(&gate)), Some(1), "{width}");
            // A port that can run needs its address, on either side.
            for pin in ["CEB", "WEB", "CLKB"] {
                for both in [false, true] {
                    let (mut a, mut b) = (cell.clone(), gate.clone());
                    b["connections"][pin] = json!([5]);
                    if both {
                        a["connections"][pin] = json!([5]);
                    }
                    assert_eq!(pair(&mut module(&a), &mut module(&b)), None, "{width} {pin}");
                }
            }
            // The data of the port in use stays an obligation.
            let mut bad = gate.clone();
            cell["connections"]["DIA0"] = json!(["x"]);
            bad["connections"]["DIA0"] = json!(["0"]);
            if width < 9 {
                assert_eq!(pair(&mut module(&cell), &mut module(&bad)), None, "{width}");
            }
        }
    }

    #[test]
    fn unused_bits_of_a_wide_ecp5_memory_need_no_data() {
        let mut cell = ecp5_ram::tests::wide();
        cell["connections"]["DIB17"] = json!(["x"]);
        let mut gate = ecp5_ram::convert(&cell, true).unwrap().0;
        gate["connections"]["DIB17"] = json!(["0"]);
        let module = |c: &Value| json!({"ports":{}, "netnames":{}, "cells":{"mem":c}});
        assert_eq!(pair(&mut module(&cell), &mut module(&gate)), Some(1));
        // The same bit may not be read on either side.
        let read = cell["connections"]["DOB17"].clone();
        let reader = json!({"type":"$not", "port_directions":{"A":"input"}, "connections":{"A":read}});
        for side in 0..2 {
            let mut modules = [module(&cell), module(&gate)];
            modules[side]["cells"]["reader"] = reader.clone();
            let [a, b] = &mut modules;
            assert_eq!(pair(a, b), None);
        }
        // Address and enable pins are always compared.
        for pin in ["ADA0", "ADB5", "DIB17"] {
            let mut bad = (cell.clone(), gate.clone());
            bad.0["connections"][pin] = json!(["x"]);
            bad.1["connections"][pin] = json!([if pin == "DIB17" { "1" } else { "0" }]);
            assert_eq!(pair(&mut module(&bad.0), &mut module(&bad.1)), None, "{pin}");
        }
    }

    #[test]
    fn disabled_ecp5_port_requires_matching_clock_and_controls() {
        let mut cell = ecp5_ram::fixture();
        cell["parameters"]["DATA_WIDTH_B"] = json!(format!("{:032b}", 18));
        for pin in ["CEB", "WEB", "CLKB"] {
            cell["connections"][pin] = json!(["0"]);
        }
        for pin in ["ADB4", "DIB17"] {
            cell["connections"][pin] = json!(["x"]);
        }
        let mut gate = ecp5_ram::convert(&cell, true).unwrap().0;
        for pin in ["ADB4", "DIB17"] {
            gate["connections"][pin] = json!(["0"]);
        }
        gate["connections"]["CLKB"] = json!(["1"]);
        gate["parameters"]["CLKBMUX"] = json!("INV");
        let module = |c: &Value| json!({"ports":{}, "netnames":{}, "cells":{"mem":c}});
        let (mut a, mut b) = (module(&cell), module(&gate));
        assert_eq!(pair(&mut a, &mut b), Some(1));
        for pin in ["CEB", "WEB", "CLKB"] {
            let port = format!("__fpga_block_0_{pin}");
            for m in [&a, &b] {
                assert_eq!(
                    m["ports"][&port],
                    json!({"direction":"output","bits":["0"]})
                );
            }
            let mut source = cell.clone();
            source["connections"][pin] = json!([5]);
            assert!(pair(&mut module(&source), &mut module(&gate)).is_none());
            let mut active = gate.clone();
            active["connections"][pin] = json!([5]);
            assert!(pair(&mut module(&cell), &mut module(&active)).is_none());
        }
        for (key, value) in [
            ("/parameters/CLKBMUX", json!("CLKB")),
            ("/connections/CLKB", json!(["0"])),
            ("/connections/ADB4", json!(["1"])),
            ("/connections/WEA", json!(["x"])),
        ] {
            let mut bad = gate.clone();
            *bad.pointer_mut(key).unwrap() = value;
            assert!(
                pair(&mut module(&cell), &mut module(&bad)).is_none(),
                "{key}"
            );
        }
    }

    fn ice_ram() -> Value {
        let mut cell = json!({
            "type":"SB_RAM40_4KNR",
            "parameters":{"INIT_A":"1010", "WRITE_MODE":"01", "READ_MODE":"01"},
            "connections":{}, "port_directions":{}
        });
        for (pin, width) in [
            ("RCLKN", 1),
            ("WCLK", 1),
            ("RE", 1),
            ("WE", 1),
            ("RCLKE", 1),
            ("WCLKE", 1),
            ("WADDR", 11),
            ("RADDR", 11),
            ("WDATA", 16),
            ("MASK", 16),
            ("RDATA", 16),
        ] {
            cell["connections"][pin] = json!((2..2 + width).collect::<Vec<_>>());
            cell["port_directions"][pin] = json!(if pin == "RDATA" { "output" } else { "input" });
        }
        json!({"ports":{}, "netnames":{}, "cells":{"mem":cell}})
    }

    #[test]
    fn ice_ram_checks_polarity_initial_contents_and_each_address_lane() {
        let mut a = ice_ram();
        pack_ice40_rams(&mut a).unwrap();
        let ram = &a["cells"]["mem_RAM"];
        assert_eq!(ram["parameters"]["NEG_CLK_R"], "1");
        assert_eq!(ram["parameters"]["NEG_CLK_W"], "0");
        assert_eq!(ram["connections"]["RCLK"], json!([2]));
        assert_eq!(ram["connections"]["RADDR_10"], json!([12]));
        assert_eq!(ram["connections"]["WDATA_15"], json!([17]));
        for (path, changed) in [
            ("/parameters/INIT_A", json!("0010")),
            ("/parameters/NEG_CLK_R", json!("0")),
            ("/connections/WADDR_0", json!(["x"])),
            ("/connections/RE", json!([])),
        ] {
            let mut b = a.clone();
            *b["cells"]["mem_RAM"].pointer_mut(path).unwrap() = changed;
            assert!(pair(&mut a.clone(), &mut b).is_none());
        }
        let mut b = a.clone();
        b["cells"]["mem_RAM"]["connections"]["RADDR_10"] = json!([42]);
        assert_eq!(pair(&mut a, &mut b), Some(1));
        // A wiring change is retained on both sides for the SAT miter.
        assert_eq!(a["ports"]["__fpga_block_0_RADDR_10"]["bits"], json!([12]));
        assert_eq!(b["ports"]["__fpga_block_0_RADDR_10"]["bits"], json!([42]));
        assert_eq!(a["ports"]["__fpga_block_0_RDATA_3"]["direction"], "input");
        assert_eq!(b["ports"]["__fpga_block_0_RCLK"]["direction"], "output");
        let mut dynamic = ice_ram();
        dynamic["cells"]["mem"]["parameters"]["INIT_FILE"] = json!("rom.hex");
        assert!(pack_ice40_rams(&mut dynamic).is_none());
    }

    #[test]
    fn ice_product_requires_all_lanes_and_matching_parameters() {
        let mut dsp = json!({
            "type":"ICESTORM_DSP",
            "parameters":{"A_REG":"0", "B_REG":"0", "MODE_8x8":"0", "B_SIGNED":"1",
                "TOP_8x8_MULT_REG":"0", "BOT_8x8_MULT_REG":"0",
                "PIPELINE_16x16_MULT_REG1":"0", "PIPELINE_16x16_MULT_REG2":"0",
                "TOPOUTPUT_SELECT":"11", "BOTOUTPUT_SELECT":"11"},
            "connections":{"CLK":[]}, "port_directions":{"CLK":"input"}
        });
        for (bus, first, count) in [("A", 2, 16), ("B", 18, 16), ("O", 34, 32)] {
            for i in 0..count {
                let key = format!("{bus}_{i}");
                dsp["connections"][&key] = json!([first + i]);
                dsp["port_directions"][&key] = json!(if bus == "O" { "output" } else { "input" });
            }
        }
        let m = unpack_product(&dsp).unwrap();
        assert_eq!(m["connections"]["B"][13], 31);
        assert_eq!(m["connections"]["O"][31], 65);
        let mut a = json!({"ports":{}, "netnames":{}, "cells":{"mul":m}});
        match_product_names(&mut a).unwrap();
        let mut b = a.clone();
        b["cells"]["mul_DSP"]["parameters"]["B_SIGNED"] = json!("0");
        assert!(pair(&mut a.clone(), &mut b).is_none());
        assert_eq!(pair(&mut a.clone(), &mut a.clone()), Some(1));
        for (path, value) in [
            ("/connections/A_1", json!([])),
            ("/connections/CLK", json!([15])),
            ("/parameters/PIPELINE_16x16_MULT_REG1", json!("1")),
        ] {
            let mut other = dsp.clone();
            *other.pointer_mut(path).unwrap() = value;
            assert!(unpack_product(&other).is_none());
        }
    }

    #[test]
    fn mac_defaults_ports_and_comparison_are_conservative() {
        let params = json!({"A_REG":"1", "MODE_8x8":"1", "BOTADDSUB_LOWERINPUT":"10"});
        let mut dsp = json!({"type":"ICESTORM_DSP", "parameters":mac_parameters(&params).unwrap(),
            "connections":{}, "port_directions":{}});
        for pin in MAC_CONTROLS.iter().chain(MAC_OUTPUTS) {
            dsp["connections"][*pin] = json!([]);
            dsp["port_directions"][*pin] = json!(if MAC_OUTPUTS.contains(pin) {
                "output"
            } else {
                "input"
            });
        }
        dsp["connections"]["CLK"] = json!([2]);
        dsp["connections"]["CO"] = json!([3]);
        for bus in ["A", "B", "C", "D", "O"] {
            for i in 0..if bus == "O" { 32 } else { 16 } {
                let key = format!("{bus}_{i}");
                dsp["connections"][&key] = if bus == "O" {
                    json!([i + 4])
                } else {
                    json!([])
                };
                dsp["port_directions"][&key] = json!(if bus == "O" { "output" } else { "input" });
            }
        }
        let mac = unpack_mac(&dsp).unwrap();
        assert_eq!(mac["connections"]["CE"], json!(["1"]));
        assert_eq!(mac["connections"]["IRSTTOP"], json!(["0"]));
        assert_eq!(mac["connections"]["D"], json!(vec!["0"; 16]));
        assert_eq!(mac["connections"]["CO"], json!([3]));
        assert!(mac["connections"].get("ACCUMCO").is_none());
        let mut gold = json!({"ports":{}, "netnames":{}, "cells":{"mul":mac}});
        gold["cells"]["mul"]["parameters"] = params;
        let mut duplicate = gold.clone();
        duplicate["cells"]["mul_DSP"] = json!({"type":"OTHER"});
        assert!(match_product_names(&mut duplicate).is_none());
        match_product_names(&mut gold).unwrap();
        let mut gate = json!({"ports":{}, "netnames":{}, "cells":{"mul_DSP":mac}});
        for (path, change) in [
            ("/parameters/MODE_8x8", json!("0")),
            ("/connections/CE", json!(["x"])),
            ("/connections/O", json!([4])),
            ("/connections/CLK", json!([])),
            ("/port_directions/CO", json!("input")),
        ] {
            let mut bad = gate.clone();
            *bad["cells"]["mul_DSP"].pointer_mut(path).unwrap() = change;
            assert!(pair(&mut gold.clone(), &mut bad).is_none());
        }
        for (path, change) in [
            ("/parameters/MODE_8x8", json!("x")),
            ("/connections/CLK", json!([])),
            ("/connections/O_31", json!([])),
            ("/port_directions/CE", json!("output")),
            ("/connections/ADDSUBTOP", json!([12, 13])),
        ] {
            let mut bad = dsp.clone();
            *bad.pointer_mut(path).unwrap() = change;
            assert!(unpack_mac(&bad).is_none());
        }
        gate["cells"]["mul_DSP"]["connections"]["CE"] = json!([100]);
        assert_eq!(pair(&mut gold, &mut gate), Some(1));
        assert_eq!(gold["ports"]["__fpga_block_0_CE"]["bits"], json!(["1"]));
        assert_eq!(gate["ports"]["__fpga_block_0_CE"]["bits"], json!([100]));
        assert_eq!(gate["ports"]["__fpga_block_0_CLK"]["direction"], "output");
        assert_eq!(
            gate["ports"]["__fpga_block_0_ADDSUBTOP"]["direction"],
            "output"
        );
        assert_eq!(gate["ports"]["__fpga_block_0_CO"]["direction"], "input");
    }

    fn ram() -> Value {
        let width = format!("{:032b}", 9);
        json!({
            "ports":{}, "netnames":{},
            "cells":{"ram":{
                "type":"DP8KC",
                "parameters":{"DATA_WIDTH_A":width,"DATA_WIDTH_B":width,"INITVAL_00":"0x00"},
                "connections":{"WEB":["0"],"CLKA":[2],"DIB0":["x"],"DIA8":["x"],"DOA8":[8],"DOB8":[9],"DOB0":[10]},
                "port_directions":{"WEB":"input","CLKA":"input","DIB0":"input","DIA8":"input","DOA8":"output","DOB8":"output","DOB0":"output"}
            }}
        })
    }

    #[test]
    fn ram_requires_identical_contents_and_unobservable_unused_data() {
        let mut routed = ram();
        for pin in ["DIB0", "DIA8"] {
            routed["cells"]["ram"]["connections"][pin] = json!([]);
        }
        let mut a = ram();
        let mut b = routed.clone();
        assert_eq!(pair(&mut a, &mut b), Some(1));
        assert_eq!(
            b["ports"]["__fpga_block_0_WEB"],
            json!({"direction":"output","bits":["0"]})
        );
        assert_eq!(
            a["ports"]["__fpga_block_0_DOB0"],
            json!({"direction":"input","bits":[10]})
        );
        for (path, value) in [
            ("/cells/ram/parameters/INITVAL_00", json!("0x01")),
            ("/cells/ram/connections/WEB", json!(["1"])),
            ("/cells/ram/connections/CLKA", json!(["x"])),
            ("/ports", json!({"y":{"bits":[8],"direction":"output"}})),
            ("/cells/ram/connections/CLKA", json!([9])),
        ] {
            let mut gold = ram();
            *gold.pointer_mut(path).unwrap() = value;
            assert_eq!(pair(&mut gold, &mut routed.clone()), None, "{path}");
        }
    }

    #[test]
    fn active_ram_data_and_address_pins_cannot_be_discarded() {
        let mut m = ram();
        let cell = &mut m["cells"]["ram"];
        assert!(!unused_ram_input("DIB0", 18, cell));
        assert!(!unused_ram_input("DIA8", 18, cell));
        assert!(!unused_ram_input("DIA1", 1, cell));
        assert!(!unused_ram_input("DIA2", 2, cell));
        assert!(!unused_ram_input("DIA5", 2, cell));
        assert!(!unused_ram_input("DIA3", 4, cell));
        assert!(unused_ram_input("DIA0", 2, cell));
        assert!(!unused_ram_input("ADB4", 9, cell));
        cell["connections"]["CEB"] = json!(["0"]);
        assert!(unused_ram_input("ADB4", 9, cell));
        cell["parameters"]["DATA_WIDTH_A"] = json!(format!("{:032b}", 18));
        assert_eq!(ram_width(&cell["parameters"]), None);
        cell["parameters"]["DATA_WIDTH_B"] = json!(format!("{:032b}", 18));
        assert_eq!(ram_width(&cell["parameters"]), Some(18));
    }

    #[test]
    fn multiplier_constants_are_proof_outputs_and_other_modes_decline() {
        let mult = json!({"ports":{},"netnames":{},"cells":{"m":{
            "type":"MULT18X18D","parameters":{},
            "connections":{"C1":["0"],"P0":[5]},
            "port_directions":{"C1":"input","P0":"output"}
        }}});
        let mut routed = mult.clone();
        routed["cells"]["m"]["connections"]["C1"] = json!([]);
        for (mux, expected) in [("0 ", Some(1)), ("1", Some(1)), ("other", None)] {
            let mut gate = routed.clone();
            gate["cells"]["m"]["parameters"]["C1MUX"] = json!(mux);
            assert_eq!(pair(&mut mult.clone(), &mut gate), expected);
            if expected.is_some() {
                assert_eq!(
                    gate["ports"]["__fpga_block_0_C1"]["bits"],
                    json!([mux.trim()])
                );
            }
        }
        routed["cells"]["m"]["parameters"]["REG_INPUTA_CLK"] = json!("CLK0");
        assert_eq!(pair(&mut mult.clone(), &mut routed), None);
    }

    #[test]
    fn used_nets_hashset_detects_port_and_cell_consumers_in_o1() {
        let m = json!({
            "ports": {
                "out_port": {"direction": "output", "bits": [10]}
            },
            "cells": {
                "ram": {
                    "type": "DP8KC",
                    "port_directions": {"DOA0": "output", "DOA1": "output", "DOA8": "output", "DOB8": "output"},
                    "connections": {"DOA0": [10], "DOA1": [11], "DOA8": [12], "DOB8": [13]}
                },
                "sink": {
                    "type": "LUT4",
                    "port_directions": {"A": "input", "Z": "output"},
                    "connections": {"A": [11], "Z": [12]}
                }
            }
        });
        let used = used_nets(&m).unwrap();
        let ram_cell = &m["cells"]["ram"];
        // Bit 10 feeds a top-level port -> used.
        assert_eq!(unused_output(&used, ram_cell, "DOA0"), Some(false));
        // Bit 11 feeds sink.A (input) -> used.
        assert_eq!(unused_output(&used, ram_cell, "DOA1"), Some(false));
        // Bits 12 and 13 appear only on output pins -> unused parity lane.
        assert_eq!(unused_parity(&used, ram_cell), Some(true));
    }
}
