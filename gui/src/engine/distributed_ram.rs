// SPDX-License-Identifier: MPL-2.0
//! MachXO and ECP5 pack each distributed 16x4 RAM into a RAMW write
//! decoder plus four independently addressed 16x1 LUTs. Match each LUT
//! by name, but prove all of its inputs from the actual routed wiring.
//! The write decoder stays in the circuit for Yosys to flatten and check.
use super::*;
use serde_json::json;

/// Both packers' get_dram_init implementations encode an unspecified bit
/// as zero. Make this part of the actual synthesis output before placement.
/// Never fill missing state in the prover, or touch unspecified signal pins.
pub(super) fn define_startup(module: &mut Value) -> usize {
    let Some(cells) = module.get_mut("cells").and_then(Value::as_object_mut) else {
        return 0;
    };
    let mut updated = 0;
    for c in cells.values_mut() {
        if c["type"] != "TRELLIS_DPR16X4" {
            continue;
        }
        let Some(bits) = c["parameters"]["INITVAL"].as_str() else {
            continue;
        };
        if bits.len() == 64
            && bits.contains('x')
            && bits.bytes().all(|x| matches!(x, b'0' | b'1' | b'x'))
        {
            updated += bits.matches('x').count();
            c["parameters"]["INITVAL"] = Value::String(bits.replace('x', "0"));
        }
    }
    updated
}

// With ECP5 the packed LUT's address pins 0 and 3 are exchanged.
// INITVAL is in physical LUT order, whereas DI and DO use logical lanes.
fn plane(init: u64, lane: usize, machxo: bool) -> u16 {
    let mut result = 0;
    for i in 0..16 {
        let address = if machxo {
            i
        } else {
            ((i & 1) << 3) | (i & 6) | ((i & 8) >> 3)
        };
        result |= (((init >> (4 * address + lane)) & 1) as u16) << i;
    }
    result
}

fn pin<'a>(c: &'a Value, name: &str, width: usize, output: bool) -> Option<&'a [Value]> {
    let bits = c["connections"][name].as_array()?;
    let dir = if output { "output" } else { "input" };
    if c["port_directions"][name] != dir
        || bits.len() != width
        || bits
            .iter()
            .any(|v| v.as_u64().is_none() && (output || (v != "0" && v != "1")))
    {
        return None;
    }
    Some(bits)
}

fn source_params(c: &Value) -> Option<u64> {
    let p = &c["parameters"];
    let s = p["INITVAL"].as_str()?;
    if p.as_object()?.len() != 3
        || s.len() != 64
        || !s.bytes().all(|b| matches!(b, b'0' | b'1'))
        || !matches!(p["WREMUX"].as_str()?, "WRE" | "INV")
        || !matches!(p["WCKMUX"].as_str()?, "WCK" | "INV")
    {
        return None;
    }
    u64::from_str_radix(s, 2).ok()
}

fn validate_lane(c: &Value, source: &Value, value: u16) -> Option<()> {
    let p = &c["parameters"];
    if c["type"] != "TRELLIS_COMB"
        || p["MODE"] != "DPRAM"
        || p["CCU2_INJECT1"] != "NO"
        || p.as_object()?.len() != 5
        || p["INITVAL"] != format!("{value:016b}")
        || p["WCKMUX"] != source["parameters"]["WCKMUX"]
        || p["WREMUX"] != source["parameters"]["WREMUX"]
    {
        return None;
    }
    // No cascaded, carry, or auxiliary output may disappear with this cell.
    for (name, bits) in c["connections"].as_object()? {
        match name.as_str() {
            "A" | "B" | "C" | "D" | "WAD0" | "WAD1" | "WAD2" | "WAD3" | "WD" | "WRE" | "WCK"
            | "F" => (),
            "FCI" if bits == &json!(["0"]) => (),
            "F1" | "FCI" | "FCO" | "FXA" | "FXB" | "OFX" | "M" | "DI0" | "DI1"
                if bits.as_array()?.is_empty() =>
            {
                ()
            }
            _ => return None,
        }
    }
    Some(())
}

/// A pair starts with identical memory contents. For any shared contents,
/// equal RAD implies equal DO. Equal data, write address, clock and enable
/// preserve that relation. Prove each pin even when the write is disabled.
pub(super) fn pair(gold: &mut Value, gate: &mut Value, machxo: bool) -> Option<usize> {
    let names: Vec<_> = gold["cells"]
        .as_object()?
        .iter()
        .filter(|(_, c)| c["type"] == "TRELLIS_DPR16X4")
        .map(|(name, _)| name.clone())
        .collect();
    let cells = gate["cells"].as_object()?;
    if names.is_empty()
        || cells
            .values()
            .filter(|c| c["type"] == "TRELLIS_RAMW")
            .count()
            != names.len()
        || cells
            .values()
            .filter(|c| c["parameters"]["MODE"] == "DPRAM")
            .count()
            != 4 * names.len()
    {
        return None;
    }
    let rad = if machxo {
        ["A", "B", "C", "D"]
    } else {
        ["D", "B", "C", "A"]
    };
    let mut obligations = HashSet::new();
    // Each read output must have a distinct driver. Never turn two
    // conflicting RAM outputs into a single shared SAT input.
    let mut source_outputs = HashSet::new();
    let mut routed_outputs = HashSet::new();
    for (index, name) in names.iter().enumerate() {
        let src = gold["cells"].as_object_mut()?.remove(name)?;
        if src["connections"].as_object()?.len() != 6 {
            return None;
        }
        let init = source_params(&src)?;
        let decoder = &gate["cells"][format!("{name}$RAMW_SLICE")];
        if decoder["type"] != "TRELLIS_RAMW"
            || !decoder["parameters"].as_object()?.is_empty()
            || decoder["connections"].as_object()?.len() != 16
        {
            return None;
        }
        for n in ["A0", "B0", "C0", "D0", "A1", "B1", "C1", "D1"] {
            pin(decoder, n, 1, false)?;
        }
        for i in 0..4 {
            for prefix in ["WADO", "WDO"] {
                pin(decoder, &format!("{prefix}{i}"), 1, true)?;
            }
        }
        for i in 0..4 {
            let lut = gate["cells"]
                .as_object_mut()?
                .remove(&format!("{name}$DPRAM_COMB{i}"))?;
            validate_lane(&lut, &src, plane(init, i, machxo))?;
            let mut compare =
                |logical: &str, width: usize, bit: usize, physical: &str| -> Option<()> {
                    let output = logical == "DO";
                    let dir = if output { "input" } else { "output" };
                    let a = &pin(&src, logical, width, output)?[bit];
                    let b = &pin(&lut, physical, 1, output)?[0];
                    // Address and clock buses often fan out to many LUTs.
                    // Deduplicate only the exact same pair of input nets.
                    // Keep every RAM output as its own independent variable.
                    if output {
                        if !source_outputs.insert(a.as_u64()?)
                            || !routed_outputs.insert(b.as_u64()?)
                        {
                            return None;
                        }
                    } else if !obligations.insert((a.clone(), b.clone())) {
                        return Some(());
                    }
                    let port = format!("__fpga_dpram_{index}_{i}_{logical}_{bit}");
                    hard_blocks::expose(gold, &port, dir, &json!([a]))?;
                    hard_blocks::expose(gate, &port, dir, &json!([b]))
                };
            for (bit, read) in rad.iter().enumerate() {
                compare("RAD", 4, bit, read)?;
                compare("WAD", 4, bit, &format!("WAD{bit}"))?;
            }
            compare("DI", 4, i, "WD")?;
            compare("DO", 4, i, "F")?;
            compare("WCK", 1, 0, "WCK")?;
            compare("WRE", 1, 0, "WRE")?;
        }
    }
    Some(names.len())
}

#[cfg(test)]
mod tests {
    use super::*;

    // A 16x4 RAM containing the word i at address i. One flip-flop
    // samples the low output bit. The two addresses are independent.
    fn fixture(machxo: bool) -> (Value, Value) {
        let mut gold = json!({
            "ports":{}, "netnames":{}, "cells":{
                "ff":{"type":"$dff","parameters":{"WIDTH":format!("{:032b}",1),"CLK_POLARITY":"1"},
                "connections":{"CLK":[2],"D":[16],"Q":[20]}}
            }
        });
        for (name, dir, bits) in [
            ("clk", "input", vec![2]),
            ("we", "input", vec![3]),
            ("d", "input", vec![4, 5, 6, 7]),
            ("ra", "input", vec![8, 9, 10, 11]),
            ("wa", "input", vec![12, 13, 14, 15]),
            ("q", "output", vec![16, 17, 18, 19]),
            ("sample", "output", vec![20]),
        ] {
            gold["ports"][name] = json!({"direction":dir,"bits":bits});
            gold["netnames"][name] = json!({"hide_name":0,"bits":bits,"attributes":{}});
        }
        gold["netnames"]["sample"]["attributes"]["init"] = json!("0");
        let mut gate = gold.clone();
        gold["cells"]["m"] = json!({
            "type":"TRELLIS_DPR16X4",
            "parameters":{"WCKMUX":"WCK","WREMUX":"WRE","INITVAL":format!("{:064b}",0xfedcba9876543210u64)},
            "connections":{"WCK":[2],"WRE":[3],"DI":[4,5,6,7],"DO":[16,17,18,19],
            "RAD":[8,9,10,11],"WAD":[12,13,14,15]},
            "port_directions":{"WCK":"input","WRE":"input","DI":"input","DO":"output","RAD":"input","WAD":"input"}
        });
        let (addr, data, init) = if machxo {
            ([0, 1, 2, 3], [0, 1, 2, 3], [0xaaaa, 0xcccc, 0xf0f0, 0xff00])
        } else {
            ([3, 1, 2, 0], [1, 3, 0, 2], [0xff00, 0xcccc, 0xf0f0, 0xaaaa])
        };
        let mut decoder =
            json!({"type":"TRELLIS_RAMW","parameters":{},"connections":{},"port_directions":{}});
        for (i, pin) in ["A", "B", "C", "D"].iter().enumerate() {
            for (name, bit, dir) in [
                (format!("{pin}0"), 12 + addr[i], "input"),
                (format!("{pin}1"), 4 + data[i], "input"),
                (format!("WADO{i}"), 21 + i, "output"),
                (format!("WDO{i}"), 25 + i, "output"),
            ] {
                decoder["connections"][&name] = json!([bit]);
                decoder["port_directions"][&name] = json!(dir);
            }
            gate["cells"][format!("m$DPRAM_COMB{i}")] = json!({
                "type":"TRELLIS_COMB",
                "parameters":{"MODE":"DPRAM","CCU2_INJECT1":"NO","WCKMUX":"WCK","WREMUX":"WRE","INITVAL":format!("{:016b}",init[i])},
                "connections":{"WCK":[2],"WRE":[3],"WD":[25+i],"F":[16+i],"A":[8+addr[0]],"B":[9],"C":[10],"D":[8+addr[3]],
                    "WAD0":[21],"WAD1":[22],"WAD2":[23],"WAD3":[24],"FCI":["0"],"OFX":[],"FCO":[]},
                "port_directions":{"WCK":"input","WRE":"input","WD":"input","A":"input","B":"input","C":"input","D":"input",
                    "WAD0":"input","WAD1":"input","WAD2":"input","WAD3":"input","F":"output","FCI":"input","OFX":"output","FCO":"output"}
            });
        }
        gate["cells"]["m$RAMW_SLICE"] = decoder;
        (gold, gate)
    }

    #[test]
    fn startup_only_defines_unspecified_distributed_memory_bits() {
        let (mut gold, _) = fixture(true);
        gold["cells"]["m"]["parameters"]["INITVAL"] = json!("10xx".repeat(16));
        gold["cells"]["m"]["connections"]["DI"][0] = json!("x");
        gold["cells"]["ff"]["parameters"]["INITVAL"] = json!("x".repeat(64));
        let mut want = gold.clone();
        want["cells"]["m"]["parameters"]["INITVAL"] = json!("1000".repeat(16));
        assert_eq!(define_startup(&mut gold), 32);
        assert_eq!(gold, want);
        assert_eq!(define_startup(&mut gold), 0);
        for bits in ["x".repeat(63), "xz".repeat(32), "0x1234".to_owned()] {
            gold["cells"]["m"]["parameters"]["INITVAL"] = json!(bits);
            assert_eq!(define_startup(&mut gold), 0);
            assert_eq!(gold["cells"]["m"]["parameters"]["INITVAL"], bits);
        }
    }

    #[test]
    fn reject_unknown_or_mismatched_state_and_unsupported_pins() {
        for machxo in [false, true] {
            let (gold, gate) = fixture(machxo);
            assert_eq!(pair(&mut gold.clone(), &mut gate.clone(), machxo), Some(1));
            assert_eq!(pair(&mut gold.clone(), &mut gate.clone(), !machxo), None);
            let mut unknown = gold.clone();
            unknown["cells"]["m"]["parameters"]["INITVAL"] = json!("x".repeat(64));
            assert_eq!(pair(&mut unknown, &mut gate.clone(), machxo), None);
            for (path, value) in [
                ("/parameters/INITVAL", json!("0".repeat(16))),
                ("/parameters/WCKMUX", json!("INV")),
                ("/parameters/WREMUX", json!("INV")),
                ("/connections/WD", json!(["x"])),
                ("/connections/WAD0", json!([])),
                ("/connections/OFX", json!([82])),
                ("/connections/F", json!([17])),
                ("/port_directions/F", json!("input")),
            ] {
                let mut bad = gate.clone();
                *bad["cells"]["m$DPRAM_COMB0"].pointer_mut(path).unwrap() = value;
                assert_eq!(pair(&mut gold.clone(), &mut bad, machxo), None, "{path}");
            }
        }
    }

    #[test]
    #[ignore = "requires bundled synthesis tool"]
    fn sat_rejects_changed_read_write_clock_and_output_connections() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        let tc = NativeToolchain::detect(root).unwrap();
        let (tx, _rx) = mpsc::channel();
        let ctx = Ctx {
            tx: &tx,
            repaint: &|| {},
            cancel: &AtomicBool::new(false),
        };
        let dir = new_run_dir("dpram_proof").unwrap();
        fs::write(dir.join("io_stubs.v"), IO_STUBS_V).unwrap();
        for machxo in [false, true] {
            let (gold, gate) = fixture(machxo);
            fs::write(
                dir.join("synth_formal.json"),
                json!({"modules":{"top":gold}}).to_string(),
            )
            .unwrap();
            let lib = simulation_models(if machxo { "machxo2" } else { "ecp5" }, "xo2", "")
                .replace("io_stubs.v", "-DFPGAFLOW_FORMAL io_stubs.v");
            let prove = |c: Value| {
                transition::prove(
                    &tc,
                    &ctx,
                    &dir,
                    "top",
                    &lib,
                    &json!({"modules":{"top":c}}).to_string(),
                    Duration::from_secs(15),
                )
                .ok()
                .unwrap()
            };
            assert!(prove(gate.clone())
                .unwrap()
                .line
                .contains("1 matched register, 1 distributed RAM with"));
            for (name, pin, replacement) in [
                ("m$RAMW_SLICE", "A0", 3),
                ("m$RAMW_SLICE", "C1", 3),
                ("m$DPRAM_COMB3", "B", 10),
                ("m$DPRAM_COMB2", "WAD0", 22),
                ("m$DPRAM_COMB2", "WCK", 3),
                ("m$DPRAM_COMB1", "WRE", 2),
                ("m$DPRAM_COMB3", "WD", 25),
                ("ff", "D", 17),
            ] {
                let mut bad = gate.clone();
                bad["cells"][name]["connections"][pin] = json!([replacement]);
                let log = dir.join("transition.log");
                if log.exists() {
                    fs::remove_file(&log).unwrap();
                }
                assert!(prove(bad).is_none(), "{machxo} {name} {pin}");
                let text = fs::read_to_string(log).unwrap();
                assert!(
                    text.contains("proof did fail") || text.contains("model found: FAIL"),
                    "{machxo} {name} {pin}"
                );
            }
        }
        let _ = fs::remove_dir_all(dir);
    }
}
