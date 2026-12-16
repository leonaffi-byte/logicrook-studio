// SPDX-License-Identifier: MPL-2.0
//! Reassemble distributed RAM only when the actual LUTs, enables, addresses,
//! muxes and placements implement the primitive. Never copy the reference RAM.
use super::*;
use serde_json::{json, Map};

type Cells = Map<String, Value>;

fn require(ok: bool, why: &str) -> Result<(), String> {
    ok.then_some(()).ok_or_else(|| why.to_owned())
}

fn take(
    cells: &mut Cells,
    name: &str,
    kind: &str,
    site: &mut String,
    bel: &str,
) -> Result<Value, String> {
    let cell = cells
        .remove(name)
        .ok_or_else(|| format!("Missing {kind} at {bel}"))?;
    let attrs = &cell["attributes"];
    let (slice, pos) = attrs["NEXTPNR_BEL"]
        .as_str()
        .and_then(|s| s.split_once('/'))
        .ok_or("No RAM placement")?;
    if site.is_empty() {
        *site = slice.to_owned();
    }
    require(
        pos == bel && site == slice && attrs["X_ORIG_TYPE"] == kind,
        "Unexpected RAM bank location or type",
    )?;
    if kind.starts_with("RAM") {
        let inv = cell["parameters"]["IS_WCLK_INVERTED"]
            .as_str()
            .ok_or("No memory clock polarity")?;
        require(
            cell["type"] == "SLICE_LUTX"
                && attrs["X_LUT_AS_DRAM"].as_str().map(str::trim) == Some("1")
                && cell["parameters"].as_object().is_some_and(|m| {
                    m.keys()
                        .all(|p| matches!(p.as_str(), "INIT" | "IS_WCLK_INVERTED"))
                })
                && !inv.is_empty()
                && inv.bytes().all(|b| b == b'0'),
            "Unsupported LUT memory mode",
        )?;
    } else {
        require(
            cell["type"] == "SELMUX2_1" && cell["parameters"] == json!({}),
            "Unsupported bank mux",
        )?;
    }
    Ok(cell)
}

fn pin(c: &Value, key: &str, constants: &HashMap<u64, &str>) -> Result<Value, String> {
    let id = c["connections"][key]
        .as_array()
        .filter(|a| a.len() == 1)
        .and_then(|a| a[0].as_u64())
        .ok_or_else(|| format!("Missing bank pin {key}"))?;
    Ok(constants.get(&id).map(|v| json!(v)).unwrap_or(json!(id)))
}

fn init(c: &Value, width: usize) -> Result<&str, String> {
    c["parameters"]["INIT"]
        .as_str()
        .filter(|s| s.len() == width && s.bytes().all(|b| matches!(b, b'0' | b'1')))
        .ok_or_else(|| "Bad distributed RAM initialization".to_string())
}

fn common(pins: &mut Value, name: &str, value: Value) -> Result<(), String> {
    if pins[name].is_null() {
        pins[name] = value;
        return Ok(());
    }
    require(
        pins[name] == value,
        &format!("Inconsistent RAM bank {name}"),
    )
}

fn ram(kind: &str, pins: Value, params: Value) -> Value {
    let mut dirs = json!({});
    for k in pins.as_object().unwrap().keys() {
        dirs[k] = json!(if k.starts_with('O') || k.starts_with("DO") {
            "output"
        } else {
            "input"
        });
    }
    json!({"type":kind,"hide_name":0,"parameters":params,"attributes":{},"connections":pins,"port_directions":dirs})
}

fn register_file(
    cells: &mut Cells,
    base: &str,
    constants: &HashMap<u64, &str>,
) -> Result<Value, String> {
    let mut site = String::new();
    let mut params = json!({});
    let mut pins = json!({});
    for (index, bank) in "ABCD".chars().enumerate() {
        let mut inputs = Vec::new();
        let mut outputs = Vec::new();
        let mut contents = Vec::new();
        for lane in 0..2 {
            let c = take(
                cells,
                &format!("{base}/DPR{index}_{lane}"),
                "RAMD32",
                &mut site,
                &format!("{bank}{}LUT", 5 + lane),
            )?;
            let wire = |k: &str| pin(&c, k, constants);
            let inputs_of = |prefix: &str| {
                (1..=5)
                    .map(|i| wire(&format!("{prefix}{i}")))
                    .collect::<Result<Vec<_>, _>>()
            };
            let di = format!("DI{}", lane + 1);
            let out = format!("O{}", lane + 5);
            require(
                c["connections"]
                    .as_object()
                    .is_some_and(|m| m.len() == 15 && m.contains_key(&di) && m.contains_key(&out))
                    && wire("A6")? == "1",
                "Unsupported RAM32M lane",
            )?;
            common(&mut pins, "WCLK", json!([wire("CLK")?]))?;
            common(&mut pins, "WE", json!([wire("WE")?]))?;
            common(&mut pins, "ADDRD", json!(inputs_of("WA")?))?;
            common(&mut pins, &format!("ADDR{bank}"), json!(inputs_of("A")?))?;
            if bank == 'D' {
                require(
                    c["connections"][&di] == json!([]) && c["connections"][&out] == json!([]),
                    "RAM32M fourth output active",
                )?;
                continue;
            }
            inputs.push(if c["connections"][&di] == json!([]) {
                json!("x")
            } else {
                wire(&di)?
            });
            outputs.push(wire(&out)?);
            contents.push(init(&c, 32)?.to_owned());
        }
        if bank != 'D' {
            pins[format!("DI{bank}")] = json!(inputs);
            pins[format!("DO{bank}")] = json!(outputs);
            // Yosys stores each two-bit word in MSB-first JSON order.
            let bits: String = contents[1]
                .chars()
                .zip(contents[0].chars())
                .flat_map(|(hi, lo)| [hi, lo])
                .collect();
            params[format!("INIT_{bank}")] = json!(bits);
        }
    }
    Ok(ram("RAM32M", pins, params))
}

fn deep(
    cells: &mut Cells,
    base: &str,
    constants: &HashMap<u64, &str>,
    uses: &HashMap<u64, usize>,
) -> Result<Value, String> {
    let mut pins = json!({});
    let mut site = String::new();
    let mut contents = String::new();
    let mut wires = Vec::new();
    for (i, bel) in ["D6LUT", "C6LUT", "B6LUT", "A6LUT"].iter().enumerate() {
        let c = take(cells, &format!("{base}/ADDR{i}"), "RAMD64E", &mut site, bel)?;
        let wire = |k: &str| pin(&c, k, constants);
        let addr = (1..=8)
            .map(|n| wire(&format!("WA{n}")))
            .collect::<Result<Vec<_>, _>>()?;
        require(
            c["connections"].as_object().is_some_and(|m| m.len() == 18),
            "Extra memory pins",
        )?;
        for n in 1..=6 {
            require(
                wire(&format!("A{n}"))? == addr[n - 1],
                "Independent read address in bank",
            )?;
        }
        common(&mut pins, "A", json!(addr))?;
        for (dst, src) in [("D", "DI1"), ("WCLK", "CLK"), ("WE", "WE")] {
            common(&mut pins, dst, json!([wire(src)?]))?;
        }
        wires.push(wire("O6")?);
        contents.insert_str(0, init(&c, 64)?);
    }
    for (level, pos, bel) in [(0, 0, "F7BMUX"), (0, 1, "F7AMUX"), (1, 0, "F8MUX")] {
        let name = format!("{base}/ADDR0$intcell$O_muxf_{level}_{pos}");
        let kind = if level == 0 { "MUXF7" } else { "MUXF8" };
        let c = take(cells, &name, kind, &mut site, bel)?;
        let wire = |k: &str| pin(&c, k, constants);
        require(
            c["connections"].as_object().is_some_and(|m| m.len() == 4)
                && wire("S0")? == pins["A"][6 + level],
            "Wrong read bank select",
        )?;
        for k in 0..2 {
            let v = wire(&k.to_string())?;
            require(
                v == wires[4 * level + 2 * pos + k]
                    && v.as_u64().and_then(|id| uses.get(&id)) == Some(&2),
                "Swapped or shared memory bank wire",
            )?;
        }
        wires.push(wire("OUT")?);
    }
    pins["O"] = json!([wires[6]]);
    Ok(ram("RAM256X1S", pins, json!({"INIT":contents})))
}

pub(super) fn rebuild(
    cells: &mut Cells,
    constants: &HashMap<u64, &str>,
) -> Result<HashSet<String>, String> {
    let mut banks = BTreeMap::new();
    for (name, c) in cells.iter() {
        if c["type"] != "SLICE_LUTX" {
            continue;
        }
        let (suffix, deep) = match c["attributes"]["X_ORIG_TYPE"].as_str() {
            Some("RAMD32") => ("/DPR0_0", false),
            Some("RAMD64E") if c["connections"]["WA8"][0].is_number() => ("/ADDR0", true),
            _ => continue,
        };
        if let Some(base) = name.strip_suffix(suffix) {
            banks.insert(base.to_owned(), deep);
        }
    }
    let mut uses = HashMap::new();
    if banks.values().any(|v| *v) {
        for c in cells.values() {
            for bits in c["connections"]
                .as_object()
                .ok_or("Missing connections")?
                .values()
            {
                for wire in bits
                    .as_array()
                    .ok_or("Invalid connection")?
                    .iter()
                    .filter_map(Value::as_u64)
                {
                    *uses.entry(wire).or_default() += 1;
                }
            }
        }
    }
    let mut done = HashSet::new();
    for (base, wide) in banks {
        let rebuilt = if wide {
            deep(cells, &base, constants, &uses)
        } else {
            register_file(cells, &base, constants)
        }
        .map_err(|e| format!("{base}: {e}"))?;
        require(
            cells.insert(base.clone(), rebuilt).is_none(),
            "Conflicting RAM name",
        )?;
        done.insert(base);
    }
    Ok(done)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn packed() -> Cells {
        let mut cells = Map::new();
        for (i, bel) in ["D6LUT", "C6LUT", "B6LUT", "A6LUT"].iter().enumerate() {
            let mut conns = json!({"CLK":[11],"WE":[12],"DI1":[13],"O6":[20+i]});
            for j in 1..=8 {
                conns[format!("WA{j}")] = json!([j + 1]);
                if j <= 6 {
                    conns[format!("A{j}")] = json!([j + 1]);
                }
            }
            cells.insert(
                format!("m/ADDR{i}"),
                json!({
                    "type":"SLICE_LUTX","attributes":{"NEXTPNR_BEL":format!("SLICE_X1Y1/{bel}"),
                    "X_ORIG_TYPE":"RAMD64E","X_LUT_AS_DRAM":"1"},
                    "parameters":{"INIT":format!("{:064b}",i+1),"IS_WCLK_INVERTED":"0"},
                    "connections":conns
                }),
            );
        }
        for (level, pos, bel, lhs, out) in [
            (0, 0, "F7BMUX", 20, 24),
            (0, 1, "F7AMUX", 22, 25),
            (1, 0, "F8MUX", 24, 26),
        ] {
            cells.insert(format!("m/ADDR0$intcell$O_muxf_{level}_{pos}"),json!({
                "type":"SELMUX2_1","parameters":{},"attributes":{"NEXTPNR_BEL":format!("SLICE_X1Y1/{bel}"),
                "X_ORIG_TYPE":if level==0 {"MUXF7"} else {"MUXF8"}},
                "connections":{"0":[lhs],"1":[lhs+1],"OUT":[out],"S0":[8+level]}
            }));
        }
        cells
    }

    #[test]
    fn bank_output_uses_physical_contents_and_address_order() {
        let mut cells = packed();
        rebuild(&mut cells, &HashMap::new()).unwrap();
        assert_eq!(cells.len(), 1);
        assert_eq!(cells["m"]["connections"]["O"], json!([26]));
        assert_eq!(
            cells["m"]["parameters"]["INIT"],
            format!("{:064b}{:064b}{:064b}{:064b}", 4, 3, 2, 1)
        );
        let mut corrupted = packed();
        corrupted.get_mut("m/ADDR0").unwrap()["parameters"]["INIT"] = json!("0".repeat(64));
        rebuild(&mut corrupted, &HashMap::new()).unwrap();
        let mut gold = json!({"cells":cells});
        let mut gate = json!({"cells":corrupted});
        assert_ne!(
            gold["cells"]["m"]["parameters"],
            gate["cells"]["m"]["parameters"]
        );
        assert!(crate::engine::hard_blocks::pair(&mut gold, &mut gate).is_none());
    }

    #[test]
    fn reject_swapped_or_divergent_banks() {
        let mut cells = packed();
        let mux = cells.get_mut("m/ADDR0$intcell$O_muxf_0_0").unwrap();
        mux["connections"]["0"] = json!([21]);
        mux["connections"]["1"] = json!([20]);
        assert!(rebuild(&mut cells, &HashMap::new()).is_err());
        for (k, v) in [("CLK", 30), ("WE", 31), ("WA7", 32), ("DI1", 33)] {
            let mut cells = packed();
            cells.get_mut("m/ADDR2").unwrap()["connections"][k] = json!([v]);
            assert!(rebuild(&mut cells, &HashMap::new()).is_err());
        }
    }
}
