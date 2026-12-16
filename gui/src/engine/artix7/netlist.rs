// SPDX-License-Identifier: MPL-2.0
//! Expand Himbaechel's packed cell and port names into Yosys Xilinx primitives.
//! Only read the winning routed design. Never fill a missing wire from the gold netlist.
use super::*;
use serde_json::json;

fn is_ff(cell: &Value) -> bool {
    matches!(
        cell["type"].as_str(),
        Some("FDRE" | "FDSE" | "FDCE" | "FDPE" | "FDRE_1" | "FDSE_1" | "FDCE_1" | "FDPE_1")
    )
}

// Resolve only explicit don't-care power-up bits before routing. Both the
// formal reference and the packer consume the same concrete initialization.
pub(in crate::engine) fn initialize(
    netlist: &mut Value,
    top: &str,
    path: &Path,
) -> Result<usize, Stop> {
    let mut changed = 0;
    if let Some(cells) = netlist["modules"][top]["cells"].as_object_mut() {
        for cell in cells.values_mut() {
            if is_ff(cell) && cell["parameters"]["INIT"] == "x" {
                cell["parameters"]["INIT"] = json!("0");
                changed += 1;
            }
        }
    }
    if changed != 0 {
        let bytes = serde_json::to_vec(netlist).map_err(|e| Stop::Refused(e.to_string()))?;
        fs::write(path, bytes)
            .map_err(|e| Stop::Refused(format!("Cannot initialize Artix-7 netlist: {e}")))?;
    }
    Ok(changed)
}

// Add the same unambiguous register aliases independently in both proof
// views. This pairs state even when the router expands a vector into bits.
// The SAT check still verifies every Q, D, clock, initial value and output.
fn tag_state(module: &mut Value) -> Result<(), String> {
    let mut aliases = Vec::new();
    for (name, cell) in module["cells"].as_object().ok_or("Missing cells")? {
        if !is_ff(cell) {
            continue;
        }
        let q = cell["connections"]["Q"][0]
            .as_u64()
            .ok_or("No flip-flop output")?;
        let alias = format!(
            "__fpga_xc7_q_{}",
            crate::chipdb::sha256_hex(name.as_bytes())
        );
        aliases.push((alias, json!({"hide_name":0,"bits":[q],"attributes":{}})));
    }
    let nets = module["netnames"]
        .as_object_mut()
        .ok_or("Missing netnames")?;
    for (name, wire) in aliases {
        if nets.insert(name, wire).is_some() {
            return Err("Conflicting register alias".into());
        }
    }
    Ok(())
}

pub(in crate::engine) fn reference(
    mut netlist: Value,
    top: &str,
    dir: &Path,
) -> Result<(), String> {
    let cells = netlist["modules"][top]["cells"]
        .as_object_mut()
        .ok_or("Missing reference cells")?;
    for cell in cells.values_mut() {
        if matches!(cell["type"].as_str(), Some("RAMB18E1" | "RAMB36E1")) {
            memory::convert(cell)?;
        }
    }
    tag_state(&mut netlist["modules"][top])?;
    let text = serde_json::to_vec(&netlist).map_err(|e| e.to_string())?;
    fs::write(dir.join("synth_formal.json"), text).map_err(|e| e.to_string())
}

// One Artix-7 LUT can implement both an O5 and an O6 function. The router
// lists them separately, but only their common physical site consumes capacity.
fn lut_sites(cells: &serde_json::Map<String, Value>, expected: u64) -> Option<u64> {
    let mut seen = HashSet::new();
    let mut sites = HashSet::new();
    for cell in cells.values().filter(|c| c["type"] == "SLICE_LUTX") {
        let bel = cell["attributes"]["NEXTPNR_BEL"].as_str()?;
        let (slice, location) = bel.split_once('/')?;
        let (x, y) = slice.strip_prefix("SLICE_X")?.split_once('Y')?;
        let x = x.parse::<u32>().ok()?;
        let y = y.parse::<u32>().ok()?;
        let [letter @ b'A'..=b'D', half @ (b'5' | b'6'), b'L', b'U', b'T'] = *location.as_bytes()
        else {
            return None;
        };
        if !seen.insert((x, y, letter, half)) {
            return None;
        }
        sites.insert((x, y, letter));
    }
    (seen.len() as u64 == expected).then_some(sites.len() as u64)
}

pub(in crate::engine) fn placed_sites(route: &Path, report: &Path) -> Option<u64> {
    let data: Value = serde_json::from_slice(&fs::read(report).ok()?).ok()?;
    let count = data["utilization"]["SLICE_LUTX"]["used"].as_u64()?;
    let design: Value = serde_json::from_slice(&fs::read(route).ok()?).ok()?;
    lut_sites(design["modules"]["top"]["cells"].as_object()?, count)
}

fn record_sites(top: &Value, usage: &mut [crate::core::UtilItem], notes: &mut Vec<String>) {
    let Some(row) = usage
        .iter_mut()
        .find(|r| r.name == "SLICE_LUTX" && r.total > 0)
    else {
        return;
    };
    let Some(sites) = top["cells"]
        .as_object()
        .and_then(|cells| lut_sites(cells, row.used))
    else {
        notes.push(
            "Could not reconcile every LUT placement. Showing raw router LUT entries.".into(),
        );
        return;
    };
    notes.push(format!(
        "{} logical LUT entries occupy {sites} physical LUT sites. {} sites use both outputs.",
        row.used,
        row.used - sites
    ));
    row.name = "LUT_SITES".into();
    row.used = sites;
    row.pct = (100 * sites / row.total) as u32;
}

// An X on a top-level output is allowed to become an empty OBUF input.
// Keep it unknown in simulation only when synthesis explicitly marked the
// very same buffer and output bit X. A dropped live net remains an error.
fn restore_unknown_outputs(routed: &mut Value, gold: &Value) -> Result<usize, String> {
    let mut outputs = HashMap::new();
    for (name, port) in routed["ports"].as_object().ok_or("Missing routed ports")? {
        if port["direction"] != "output" {
            continue;
        }
        for (bit, wire) in port["bits"]
            .as_array()
            .ok_or("Missing output bits")?
            .iter()
            .enumerate()
        {
            if let Some(id) = wire.as_u64() {
                outputs.insert(id, gold["ports"][name]["bits"][bit].clone());
            }
        }
    }
    let mut count = 0;
    for (name, cell) in routed["cells"]
        .as_object_mut()
        .ok_or("Missing routed cells")?
    {
        if !disconnected_output(cell) {
            continue;
        }
        let orig = name
            .strip_suffix("$intcell$OBUF")
            .ok_or("Unknown output buffer name")?;
        let reference = &gold["cells"][orig];
        let port = &cell["connections"]["OUT"];
        let bit = port[0]
            .as_u64()
            .and_then(|id| outputs.get(&id))
            .filter(|v| v.is_u64());
        if reference["type"] != "OBUF"
            || reference["connections"]["I"] != json!(["x"])
            || cell["attributes"]["X_ORIG_PORT_IN"] != "I"
            || cell["attributes"]["X_ORIG_PORT_OUT"] != "O"
            || port.as_array().is_none_or(|v| v.len() != 1)
            || bit.is_none_or(|id| reference["connections"]["O"] != json!([id]))
        {
            return Err(format!("Unverified disconnected output {name}"));
        }
        cell["connections"]["IN"] = json!(["x"]);
        count += 1;
    }
    Ok(count)
}

fn disconnected_output(c: &Value) -> bool {
    matches!(
        c["type"].as_str(),
        Some("IOB18_OUTBUF_DCIEN" | "IOB33_OUTBUF")
    ) && c["attributes"]["X_ORIG_TYPE"] == "OBUF"
        && c["connections"]["IN"].as_array().is_some_and(Vec::is_empty)
}

pub(in crate::engine) fn prepare(
    source: &Path,
    top_name: &str,
    dir: &Path,
    usage: &mut [crate::core::UtilItem],
    notes: &mut Vec<String>,
) -> std::io::Result<Result<String, String>> {
    let payload = fs::read(source)?;
    fs::write(dir.join("post_pnr.json"), &payload)?;
    let mut data: Value = match serde_json::from_slice(&payload) {
        Ok(data) => data,
        Err(e) => return Ok(Err(e.to_string())),
    };
    record_sites(&data["modules"]["top"], usage, notes);
    let top = &mut data["modules"]["top"];
    if top["cells"]
        .as_object()
        .is_some_and(|m| m.values().any(disconnected_output))
    {
        let gold = fs::read(dir.join("synth.json"))
            .ok()
            .and_then(|s| serde_json::from_slice::<Value>(&s).ok());
        let Some(gold) = gold else {
            return Ok(Err("Cannot check disconnected output buffers".into()));
        };
        match restore_unknown_outputs(top, &gold["modules"][top_name]) {
            Err(e) => return Ok(Err(e)),
            Ok(n) => notes.push(format!("{n} unconnected output bits were undefined in synthesis. Their values are unspecified on hardware.")),
        }
    }
    Ok(normalize(data).and_then(|text| {
        if text.contains("IBUFDS") {
            fs::write(dir.join("artix7_clock.v"), include_str!("ibufds.v"))
                .map_err(|e| e.to_string())?;
        }
        if text.contains("FPGAFLOW_X7_BRAM") {
            fs::write(dir.join("artix7_ram.v"), include_str!("ram18.v"))
                .map_err(|e| e.to_string())?;
        }
        fs::write(dir.join("post_route.json"), &text).map_err(|e| e.to_string())?;
        Ok(text)
    }))
}

fn normalize(mut data: Value) -> Result<String, String> {
    let top = &mut data["modules"]["top"];
    // Unused outputs within a partially used bus need distinct dangling
    // wires. Connecting them to X would drive constants in Yosys.
    let mut spare = ["ports", "netnames"]
        .into_iter()
        .filter_map(|k| top[k].as_object())
        .flat_map(|m| m.values())
        .filter_map(|net| net["bits"].as_array())
        .flatten()
        .filter_map(Value::as_u64)
        .max()
        .unwrap_or(1);
    let cells = top["cells"]
        .as_object_mut()
        .ok_or("Missing routed top cells")?;
    let mut constants = HashMap::new();
    for c in cells.values() {
        if let Some(wires) = c["connections"].as_object() {
            spare = spare.max(
                wires
                    .values()
                    .filter_map(Value::as_array)
                    .flatten()
                    .filter_map(Value::as_u64)
                    .max()
                    .unwrap_or(1),
            );
        }
        let bit = match c["type"].as_str() {
            Some("PSEUDO_VCC") => "1",
            Some("PSEUDO_GND") => "0",
            _ => continue,
        };
        let id = c["connections"]["Y"][0]
            .as_u64()
            .ok_or("Missing constant driver")?;
        if constants.insert(id, bit).is_some() {
            return Err("Multiple constant drivers".into());
        }
    }
    cells.retain(|_, c| {
        !matches!(
            c["type"].as_str(),
            Some("PAD" | "PSEUDO_VCC" | "PSEUDO_GND")
        )
    });
    let rebuilt = banks::rebuild(cells, &constants)?;
    for (name, c) in cells {
        if rebuilt.contains(name) {
            continue;
        }
        if c["type"] == "RAMB36E1_RAMB36E1" {
            memory::merge_planes(c, &constants).map_err(|e| format!("{name}: {e}"))?;
        }
        unpack(c, &constants, &mut spare).map_err(|e| format!("{name}: {e}"))?;
        if matches!(c["type"].as_str(), Some("RAMB18E1" | "RAMB36E1")) {
            memory::convert(c)?;
        }
    }
    // Physical routing metadata can be several times larger than the logical design.
    if let Some(m) = top.as_object_mut() {
        m.remove("settings");
    }
    if let Some(nets) = top["netnames"].as_object_mut() {
        for net in nets.values_mut() {
            net["attributes"] = json!({});
        }
    }
    tag_state(top)?;
    serde_json::to_string(&data).map_err(|e| e.to_string())
}

// Storage uses fixed one-based physical address pins. Do not infer
// feedback or assume the unused address of a dual-port RAM is tied low.
fn unpack_storage(c: &Value, kind: &str, constants: &HashMap<u64, &str>) -> Result<Value, String> {
    let conns = &c["connections"];
    let wire = |pin: &str| -> Result<Value, String> {
        let id = conns[pin][0]
            .as_u64()
            .ok_or_else(|| format!("Missing storage pin {pin}"))?;
        Ok(constants.get(&id).map(|v| json!(v)).unwrap_or(json!(id)))
    };
    let mut pins = json!({});
    let mut params = c["parameters"].clone();
    let mut dirs = json!({});
    let mut model = kind;
    if matches!(kind, "SRLC32E" | "SRL16E") {
        if kind == "SRL16E" {
            // Packed SRL16E uses DI2 and A2..A5. Original port metadata
            // predates the packer's address shift, so read the physical pins.
            if wire("A1")? != json!("1") || wire("A6")? != json!("1") {
                return Err("Unsupported SRL16E mode pins".into());
            }
            for i in 0..4 {
                pins[format!("A{i}")] = json!([wire(&format!("A{}", i+2))?]);
            }
        } else {
            let addr = (1..=5)
                .map(|i| wire(&format!("A{i}")))
                .collect::<Result<Vec<_>, _>>()?;
            pins["A"] = json!(addr);
        }
        pins["CLK"] = json!([wire("CLK")?]);
        pins["CE"] = json!([wire("WE")?]);
        pins["Q"] = json!([wire("O6")?]);
        if let Some(wclk) = params
            .as_object_mut()
            .and_then(|p| p.remove("IS_WCLK_INVERTED"))
        {
            if params["IS_CLK_INVERTED"] != wclk {
                return Err("Inconsistent shift clock polarity".into());
            }
        }
    } else {
        model = "RAM64X1S";
        for i in 1..=6 {
            let addr = wire(&format!("A{i}"))?;
            if addr != wire(&format!("WA{i}"))? {
                return Err("Independent LUT RAM write address".into());
            }
            pins[format!("A{}", i - 1)] = json!([addr]);
        }
        pins["WE"] = json!([wire("WE")?]);
        pins["WCLK"] = json!([wire("CLK")?]);
        pins["O"] = json!([wire("O6")?]);
    }
    for (key, values) in conns.as_object().ok_or("No storage pins")? {
        if values.as_array().is_some_and(Vec::is_empty) {
            continue;
        }
        if key == if kind == "SRL16E" { "DI2" } else { "DI1" } {
            continue;
        }
        if !matches!(
            key.as_str(),
            "CLK" | "WE" | "O6" | "A1" | "A2" | "A3" | "A4" | "A5" | "A6"
        ) && !(kind == "RAMD64E"
            && matches!(key.as_str(), "WA1" | "WA2" | "WA3" | "WA4" | "WA5" | "WA6"))
        {
            return Err(format!("Unexpected storage pin {key}"));
        }
    }
    pins["D"] = json!([wire(if kind == "SRL16E" { "DI2" } else { "DI1" })?]);
    for key in pins.as_object().unwrap().keys() {
        dirs[key] = json!(if matches!(key.as_str(), "O" | "Q") {
            "output"
        } else {
            "input"
        });
    }
    Ok(
        json!({"hide_name":c["hide_name"],"type":model,"attributes":{},"parameters":params,"port_directions":dirs,"connections":pins}),
    )
}

// The packer may end a split carry chain with a sum output and no carry.
// DI[i] only influences the carry and higher sums. S[i] drives its own sum too.
fn unused_carry_pin(pins: &Value, port: &str, bit: usize) -> bool {
    if bit >= 4 || !matches!(port, "S" | "DI") {
        return false;
    }
    let empty = |name: String| pins[name].as_array().is_some_and(Vec::is_empty);
    (bit..4)
        .all(|i| empty(format!("CO{i}")) && ((i == bit && port == "DI") || empty(format!("O{i}"))))
}

fn unpack(c: &mut Value, constants: &HashMap<u64, &str>, spare: &mut u64) -> Result<(), String> {
    let attrs = &c["attributes"];
    let kind = c["type"].as_str().ok_or("Missing packed type")?;
    let orig = attrs["X_ORIG_TYPE"].as_str().unwrap_or("");
    if kind == "SLICE_LUTX" && matches!(orig, "RAMD64E" | "SRLC32E" | "SRL16E") {
        *c = unpack_storage(c, orig, constants)?;
        return Ok(());
    }
    let lut = kind == "SLICE_LUTX";
    let dsp = kind == "DSP48E1_DSP48E1";
    match (kind, orig) {
        ("SLICE_LUTX", "LUT1" | "LUT2" | "LUT3" | "LUT4" | "LUT5" | "LUT6")
        | (
            "SLICE_FFX",
            "FDRE" | "FDSE" | "FDCE" | "FDPE" | "FDRE_1" | "FDSE_1" | "FDCE_1" | "FDPE_1",
        )
        | ("IOB33_INBUF_EN" | "IOB18_INBUF_DCIEN", "IBUF")
        | ("IOB33M_INBUF_EN" | "IOB18M_INBUF_DCIEN", "IBUFDS")
        | ("IOB33_OUTBUF" | "IOB18_OUTBUF_DCIEN", "OBUF" | "OBUFT")
        | ("CARRY4", "CARRY4")
        | ("BUFGCTRL", "BUFGCTRL")
        | ("RAMB18E1_RAMB18E1", "RAMB18E1")
        | ("RAMB36E1_RAMB36E1", "RAMB36E1")
        | ("DSP48E1_DSP48E1", "DSP48E1")
        | ("SELMUX2_1", "MUXF7" | "MUXF8")
        | ("MUXF7", "MUXF7")
        | ("MUXF8", "MUXF8") => {}
        _ => return Err(format!("No simulation model for {kind} ({orig})")),
    }
    let mut params = c["parameters"].clone();
    let wide = orig == "RAMB18E1" && params["RAM_MODE"] == "SDP";
    if wide {
        // In x36 SDP the four physical A enables are tied low. Each B
        // enable drives two pins. Validate every copy before merging.
        for (bus, count) in [("WEA", 4), ("WEBWE", 8)] {
            for i in 0..count {
                let name = format!("{bus}{i}");
                let wires = &c["connections"][&name];
                let logical = &attrs[format!("X_ORIG_PORT_{name}")];
                let valid = if bus == "WEA" {
                    logical.is_null()
                        && wires[0]
                            .as_u64()
                            .is_some_and(|id| constants.get(&id) == Some(&"0"))
                } else {
                    logical == &format!("WEBWE[{}]", i / 2)
                };
                if !valid
                    || c["port_directions"][&name] != "input"
                    || !wires.as_array().is_some_and(|v| v.len() == 1)
                {
                    return Err(format!("Invalid RAMB18E1 SDP pin {name}"));
                }
            }
        }
    }
    let mut pins = BTreeMap::<String, Vec<Value>>::new();
    let mut dirs = BTreeMap::<String, String>::new();
    let high = attrs["DSP_VCC_PINS"].as_str().unwrap_or("");
    let low = attrs["DSP_GND_PINS"].as_str().unwrap_or("");
    for (phys, wires) in c["connections"].as_object().ok_or("Missing connections")? {
        let Some(logical) = attrs[format!("X_ORIG_PORT_{phys}")].as_str() else {
            // In a shared 5/6-LUT, the other half has independent data inputs.
            if lut && matches!(phys.as_str(), "A1" | "A2" | "A3" | "A4" | "A5" | "A6") {
                continue;
            }
            if wide && matches!(phys.as_str(), "WEA0" | "WEA1" | "WEA2" | "WEA3") {
                continue;
            }
            if orig == "RAMB18E1" {
                let expected = match phys.as_str() {
                    "ADDRATIEHIGH0" | "ADDRATIEHIGH1" | "ADDRBTIEHIGH0" | "ADDRBTIEHIGH1" => {
                        Some("1")
                    }
                    "WEBWE4" | "WEBWE5" | "WEBWE6" | "WEBWE7" => Some("0"),
                    _ => None,
                };
                if expected.is_some()
                    && wires[0].as_u64().and_then(|id| constants.get(&id)).copied() == expected
                {
                    continue;
                }
            }
            return Err(format!("Missing logical port for {phys}"));
        };
        let (port, index) = if let Some((name, index)) = logical.split_once('[') {
            let bit = index
                .strip_suffix(']')
                .and_then(|s| s.parse::<usize>().ok())
                .filter(|n| *n < 256)
                .ok_or("Invalid bus index")?;
            (name, bit)
        } else {
            (logical, 0)
        };
        let dir = c["port_directions"][phys]
            .as_str()
            .ok_or("Missing pin direction")?;
        let wire = wires.as_array().ok_or("Invalid connection")?;
        let mut bit = match wire.as_slice() {
            [v] => v
                .as_u64()
                .and_then(|n| constants.get(&n))
                .map(|b| json!(b))
                .unwrap_or_else(|| v.clone()),
            [] if dir == "output" => {
                *spare = spare.checked_add(1).ok_or("No free wire ID")?;
                json!(*spare)
            }
            [] if orig == "CARRY4" && matches!(port, "CI" | "CYINIT") => json!("0"),
            [] if orig == "CARRY4" && unused_carry_pin(&c["connections"], port, index) => {
                json!("0")
            }
            [] if dsp && high.split_whitespace().any(|p| p == phys) => json!("1"),
            [] if dsp
                && (low.split_whitespace().any(|p| p == phys)
                    // The XC7 packer disconnects only GND on cascade inputs.
                    || matches!(port, "ACIN" | "BCIN" | "PCIN" | "CARRYCASCIN" | "MULTSIGNIN")) =>
            {
                json!("0")
            }
            _ => return Err(format!("Unexpected connection on {phys} ({logical})")),
        };
        if dsp {
            // cells_sim.v rejects nonzero DSP inversion masks. Fold them into
            // constant control inputs only. A dynamic inversion needs a model.
            if let Some(inv) = params
                .as_object_mut()
                .and_then(|p| p.remove(&format!("IS_{logical}_INVERTED")))
            {
                let value = inv
                    .as_str()
                    .and_then(|s| u64::from_str_radix(s, 2).ok())
                    .ok_or("Invalid DSP inversion")?;
                match (value, bit.as_str()) {
                    (0, _) => {}
                    (1, Some("1")) => bit = json!("0"),
                    (1, Some("0")) => bit = json!("1"),
                    _ => return Err(format!("Unsupported DSP inversion on {logical}")),
                }
            }
        }
        if lut && dir == "input" {
            // nextpnr can collapse repeated connections (e.g. I3 and I4
            // padded with GND) onto one pin and lists all original names.
            let width = orig.as_bytes()[3] - b'0';
            if logical.trim().is_empty() {
                return Err("Missing LUT input name".into());
            }
            for name in logical.split_whitespace() {
                if !matches!(name.as_bytes(), [b'I', n @ b'0'..=b'5'] if *n - b'0' < width) {
                    return Err(format!("Invalid LUT input {name}"));
                }
                if pins.insert(name.into(), vec![bit.clone()]).is_some() {
                    return Err(format!("Duplicate {name}"));
                }
                dirs.insert(name.into(), dir.into());
            }
            continue;
        }
        let bits = pins.entry(port.to_owned()).or_default();
        if bits.len() <= index {
            bits.resize(index + 1, Value::Null);
        }
        if !bits[index].is_null() {
            if orig == "RAMB18E1"
                && ((!wide && port == "WEA") || (wide && port == "WEBWE"))
                && bits[index] == bit
            {
                continue;
            }
            return Err(format!("Duplicate {logical}"));
        }
        bits[index] = bit;
        dirs.insert(port.to_owned(), dir.to_owned());
    }
    if wide {
        if pins
            .insert("WEA".into(), vec![json!("0"), json!("0")])
            .is_some()
        {
            return Err("Unexpected RAMB18E1 SDP write pin".into());
        }
        dirs.insert("WEA".into(), "input".into());
    }
    if pins.values().flatten().any(Value::is_null) {
        return Err("Incomplete bus".into());
    }
    if matches!(orig, "MUXF7" | "MUXF8")
        && (pins.len() != 4
            || ["I0", "I1", "S", "O"]
                .iter()
                .any(|&p| !pins.contains_key(p)))
    {
        return Err("Incomplete wide multiplexer".into());
    }
    if lut {
        let n = usize::from(orig.as_bytes()[3] - b'0');
        if pins.len() != n + 1
            || dirs.get("O").map(String::as_str) != Some("output")
            || !(0..n).all(|i| dirs.get(&format!("I{i}")).map(String::as_str) == Some("input"))
        {
            return Err("Incomplete LUT".into());
        }
    }
    *c = json!({"hide_name":c["hide_name"],"type":orig,"attributes":{},"parameters":params,"port_directions":dirs,"connections":pins});
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn srl16_recovers_physical_taps_and_rejects_unexpected_mode() {
        let mut cell = json!({
            "type":"SLICE_LUTX","parameters":{"INIT":"0000000011001010",
                "IS_CLK_INVERTED":"0","IS_WCLK_INVERTED":"0"},
            "connections":{"A1":[1],"A2":[21],"A3":[22],"A4":[23],"A5":[24],
                "A6":[1],"DI2":[25],"CLK":[26],"WE":[27],"O6":[28]}
        });
        let constants = HashMap::from([(1,"1"),(2,"0")]);
        let logical = unpack_storage(&cell, "SRL16E", &constants).unwrap();
        let pins = &logical["connections"];
        assert_eq!(pins["A0"],json!([21]));
        assert_eq!(pins["A3"],json!([24]));
        assert_eq!(pins["D"],json!([25]));
        assert_eq!(pins["Q"],json!([28]));
        cell["connections"]["A1"] = json!([2]);
        assert!(unpack_storage(&cell, "SRL16E", &constants).is_err());
    }
    #[test]
    fn disconnected_output_must_be_unknown_on_the_same_source_pin() {
        let routed = json!({"ports":{"data":{"direction":"output","bits":[7,8]}},
            "cells":{"io$intcell$OBUF":{"type":"IOB18_OUTBUF_DCIEN",
              "attributes":{"X_ORIG_TYPE":"OBUF","X_ORIG_PORT_IN":"I","X_ORIG_PORT_OUT":"O"},
              "connections":{"IN":[],"OUT":[8]}}}});
        let gold = json!({"ports":{"data":{"direction":"output","bits":[2,3]}},
            "cells":{"io":{"type":"OBUF","connections":{"I":["x"],"O":[3]}}}});
        let mut good = routed.clone();
        assert_eq!(restore_unknown_outputs(&mut good, &gold).unwrap(), 1);
        assert_eq!(
            good["cells"]["io$intcell$OBUF"]["connections"]["IN"],
            json!(["x"])
        );
        for (pin, value) in [("I", json!([4])), ("I", json!(["0"])), ("O", json!([2]))] {
            let mut wrong = gold.clone();
            wrong["cells"]["io"]["connections"][pin] = value;
            assert!(restore_unknown_outputs(&mut routed.clone(), &wrong).is_err());
        }
    }

    #[test]
    fn dsp_cascade_restores_only_grounded_pins_and_preserves_live_wires() {
        let mut c = json!({"type":"DSP48E1_DSP48E1", "parameters":{},
            "attributes":{"X_ORIG_TYPE":"DSP48E1", "X_ORIG_PORT_CARRYCASCIN":"CARRYCASCIN",
                "X_ORIG_PORT_MULTSIGNIN":"MULTSIGNIN", "X_ORIG_PORT_PCIN0":"PCIN[0]",
                "X_ORIG_PORT_PCIN1":"PCIN[1]", "X_ORIG_PORT_RSTP":"RSTP"},
            "port_directions":{"CARRYCASCIN":"input","MULTSIGNIN":"input","PCIN0":"input",
                "PCIN1":"input","RSTP":"input"},
            "connections":{"CARRYCASCIN":[],"MULTSIGNIN":[],"PCIN0":[12],"PCIN1":[11],"RSTP":[]}});
        let mut spare = 12;
        assert!(unpack(&mut c, &HashMap::new(), &mut spare).is_err());
        c["connections"]["RSTP"] = json!([3]);
        unpack(&mut c, &HashMap::new(), &mut spare).unwrap();
        assert_eq!(c["connections"]["CARRYCASCIN"], json!(["0"]));
        assert_eq!(c["connections"]["MULTSIGNIN"], json!(["0"]));
        assert_eq!(c["connections"]["PCIN"], json!([12, 11]));
        assert_eq!(c["connections"]["RSTP"], json!([3]));
    }

    #[test]
    fn lut_usage_pairs_only_the_two_outputs_of_one_physical_lut() {
        let mut top = json!({"cells":{
            "lo":{"type":"SLICE_LUTX","attributes":{"NEXTPNR_BEL":"SLICE_X3Y13/A5LUT"}},
            "hi":{"type":"SLICE_LUTX","attributes":{"NEXTPNR_BEL":"SLICE_X3Y13/A6LUT"}},
            "other":{"type":"SLICE_LUTX","attributes":{"NEXTPNR_BEL":"SLICE_X3Y13/B6LUT"}},
            "other_slice":{"type":"SLICE_LUTX","attributes":{"NEXTPNR_BEL":"SLICE_X3Y14/A6LUT"}},
            "reg":{"type":"SLICE_FFX"}
        }});
        let mut rows = [crate::core::UtilItem {
            name: "SLICE_LUTX".into(),
            used: 4,
            total: 100,
            pct: 4,
        }];
        let mut notes = Vec::new();
        record_sites(&top, &mut rows, &mut notes);
        assert_eq!(
            (rows[0].name.as_str(), rows[0].used, rows[0].pct),
            ("LUT_SITES", 3, 3)
        );
        assert!(notes[0].contains("4 logical LUT entries"));
        assert_eq!(lut_sites(top["cells"].as_object().unwrap(), 3), None);
        for label in ["SLICE_X3Y13/A6LUT", "BAD/A5LUT", "SLICE_X3Y13/AFF"] {
            top["cells"]["lo"]["attributes"]["NEXTPNR_BEL"] = json!(label);
            assert_eq!(lut_sites(top["cells"].as_object().unwrap(), 4), None);
        }
    }
    #[test]
    fn split_carry_only_tolerates_disconnected_dead_inputs() {
        let mut pins = json!({"CO2":[],"CO3":[],"O2":[45],"O3":[]});
        assert!(unused_carry_pin(&pins, "DI", 2));
        assert!(!unused_carry_pin(&pins, "S", 2));
        assert!(unused_carry_pin(&pins, "S", 3));
        pins["O3"] = json!([46]);
        assert!(!unused_carry_pin(&pins, "DI", 2));
        pins["O3"] = json!([]);
        pins["CO2"] = json!([47]);
        assert!(!unused_carry_pin(&pins, "DI", 2));
    }
    #[test]
    fn uses_routed_pin_order_and_rejects_missing_inputs() {
        let mut c = json!({"type":"SLICE_LUTX","hide_name":0,"attributes":{"X_ORIG_TYPE":"LUT2","X_ORIG_PORT_A2":"I0","X_ORIG_PORT_A1":"I1","X_ORIG_PORT_O6":"O"},
        "parameters":{"INIT":"1010"},"connections":{"A1":[8],"A2":[7],"A6":[5],"O6":[9]},
        "port_directions":{"A1":"input","A2":"input","A6":"input","O6":"output"}});
        let mut broken = c.clone();
        broken["connections"]["A1"] = json!([]);
        assert!(unpack(&mut broken, &HashMap::new(), &mut 100).is_err());
        unpack(&mut c, &HashMap::new(), &mut 100).unwrap();
        assert_eq!(c["connections"], json!({"I0":[7],"I1":[8],"O":[9]}));
    }

    #[test]
    fn shared_lut_input_restores_every_logical_pin() {
        let mut cell = json!({"type":"SLICE_LUTX","hide_name":1,
            "attributes":{"X_ORIG_TYPE":"LUT3","X_ORIG_PORT_A1":"I2 I0","X_ORIG_PORT_A2":"I1","X_ORIG_PORT_O5":"O"},
            "parameters":{"INIT":"10101010"},"connections":{"A1":[20],"A2":[7],"A3":[],"O5":[9]},
            "port_directions":{"A1":"input","A2":"input","A3":"input","O5":"output"}});
        for bad in ["I2 I2", "I0 I1", "I2 I3", "I2 O", "I2 I0 extra", "I0"] {
            let mut broken = cell.clone();
            broken["attributes"]["X_ORIG_PORT_A1"] = json!(bad);
            assert!(unpack(&mut broken, &HashMap::new(), &mut 50).is_err());
        }
        unpack(&mut cell, &HashMap::from([(20, "0")]), &mut 50).unwrap();
        assert_eq!(
            cell["connections"],
            json!({"I0":["0"],"I1":[7],"I2":["0"],"O":[9]})
        );
    }
}
